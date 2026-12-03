import hashlib
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Flask, Response, jsonify, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from db import get_db, index_hashtags, init_db, utc_now_iso

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

ALLOWED_IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp"}

app = Flask(__name__)
app.secret_key = os.environ.get("WEY_SECRET_KEY", "wey-dev-secret-change-in-prod-2026")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB


def current_user_id():
    return session.get("user_id")


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        uid = current_user_id()
        if not uid:
            return jsonify({"error": "Authentication required"}), 401
        return fn(*args, **kwargs)

    return wrapper


def save_uploaded_file(file_storage, prefix="media"):
    if not file_storage or not file_storage.filename:
        return None
    filename = secure_filename(file_storage.filename)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_IMAGE_EXTS:
        return None
    unique_name = f"{prefix}_{uuid.uuid4().hex[:12]}.{ext}"
    dest = os.path.join(UPLOAD_DIR, unique_name)
    file_storage.save(dest)
    return f"/static/uploads/{unique_name}"


def serialize_user(conn, row, viewer_id=None):
    if not row:
        return None
    uid = row["id"]
    followers_count = conn.execute(
        "SELECT COUNT(*) AS c FROM follows WHERE following_id = ?", (uid,)
    ).fetchone()["c"]
    following_count = conn.execute(
        "SELECT COUNT(*) AS c FROM follows WHERE follower_id = ?", (uid,)
    ).fetchone()["c"]
    posts_count = conn.execute(
        "SELECT COUNT(*) AS c FROM posts WHERE user_id = ? AND reply_to_id IS NULL", (uid,)
    ).fetchone()["c"]
    is_following = False
    follows_you = False
    if viewer_id and viewer_id != uid:
        is_following = (
            conn.execute(
                "SELECT 1 FROM follows WHERE follower_id = ? AND following_id = ?",
                (viewer_id, uid),
            ).fetchone()
            is not None
        )
        follows_you = (
            conn.execute(
                "SELECT 1 FROM follows WHERE follower_id = ? AND following_id = ?",
                (uid, viewer_id),
            ).fetchone()
            is not None
        )
    avatar = row["avatar_url"] or f"/api/avatar/{row['username']}"
    banner = row["banner_url"] or f"/api/banner/{row['username']}"
    return {
        "id": uid,
        "username": row["username"],
        "display_name": row["display_name"],
        "bio": row["bio"],
        "location": row["location"],
        "website": row["website"],
        "avatar_url": avatar,
        "banner_url": banner,
        "verified": bool(row["verified"]),
        "pinned_post_id": row["pinned_post_id"],
        "created_at": row["created_at"],
        "followers_count": followers_count,
        "following_count": following_count,
        "posts_count": posts_count,
        "is_following": is_following,
        "follows_you": follows_you,
    }


def serialize_poll(conn, post_id, viewer_id=None):
    poll = conn.execute("SELECT * FROM polls WHERE post_id = ?", (post_id,)).fetchone()
    if not poll:
        return None
    options = conn.execute(
        "SELECT * FROM poll_options WHERE poll_id = ? ORDER BY position ASC", (poll["id"],)
    ).fetchall()
    total_votes = conn.execute(
        "SELECT COUNT(*) AS c FROM poll_votes WHERE poll_id = ?", (poll["id"],)
    ).fetchone()["c"]
    user_vote = None
    if viewer_id:
        uv = conn.execute(
            "SELECT option_id FROM poll_votes WHERE poll_id = ? AND user_id = ?",
            (poll["id"], viewer_id),
        ).fetchone()
        if uv:
            user_vote = uv["option_id"]

    expired = poll["expires_at"] <= utc_now_iso()
    opt_list = []
    for opt in options:
        cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM poll_votes WHERE option_id = ?", (opt["id"],)
        ).fetchone()["c"]
        pct = round((cnt / total_votes) * 100) if total_votes > 0 else 0
        opt_list.append(
            {
                "id": opt["id"],
                "label": opt["label"],
                "votes": cnt,
                "percent": pct,
            }
        )
    return {
        "id": poll["id"],
        "expires_at": poll["expires_at"],
        "expired": expired,
        "total_votes": total_votes,
        "user_vote_option_id": user_vote,
        "options": opt_list,
    }


def serialize_post(conn, row, viewer_id=None, include_quote=True, reposted_by=None):
    if not row:
        return None
    pid = row["id"]
    author_row = conn.execute("SELECT * FROM users WHERE id = ?", (row["user_id"],)).fetchone()
    likes_count = conn.execute("SELECT COUNT(*) AS c FROM likes WHERE post_id = ?", (pid,)).fetchone()["c"]
    reposts_count = conn.execute("SELECT COUNT(*) AS c FROM reposts WHERE post_id = ?", (pid,)).fetchone()["c"]
    replies_count = conn.execute("SELECT COUNT(*) AS c FROM posts WHERE reply_to_id = ?", (pid,)).fetchone()["c"]
    quotes_count = conn.execute("SELECT COUNT(*) AS c FROM posts WHERE quote_of_id = ?", (pid,)).fetchone()["c"]

    liked = False
    reposted = False
    bookmarked = False
    if viewer_id:
        liked = (
            conn.execute("SELECT 1 FROM likes WHERE user_id = ? AND post_id = ?", (viewer_id, pid)).fetchone()
            is not None
        )
        reposted = (
            conn.execute("SELECT 1 FROM reposts WHERE user_id = ? AND post_id = ?", (viewer_id, pid)).fetchone()
            is not None
        )
        bookmarked = (
            conn.execute("SELECT 1 FROM bookmarks WHERE user_id = ? AND post_id = ?", (viewer_id, pid)).fetchone()
            is not None
        )

    reply_to_user = None
    if row["reply_to_id"]:
        parent = conn.execute(
            "SELECT u.username FROM posts p JOIN users u ON p.user_id = u.id WHERE p.id = ?",
            (row["reply_to_id"],),
        ).fetchone()
        if parent:
            reply_to_user = parent["username"]

    quoted_post = None
    if include_quote and row["quote_of_id"]:
        q_row = conn.execute("SELECT * FROM posts WHERE id = ?", (row["quote_of_id"],)).fetchone()
        if q_row:
            quoted_post = serialize_post(conn, q_row, viewer_id=viewer_id, include_quote=False)

    return {
        "id": pid,
        "content": row["content"],
        "media_url": row["media_url"],
        "media_type": row["media_type"],
        "reply_to_id": row["reply_to_id"],
        "reply_to_username": reply_to_user,
        "quote_of_id": row["quote_of_id"],
        "quoted_post": quoted_post,
        "reply_policy": row["reply_policy"],
        "views_count": row["views_count"],
        "created_at": row["created_at"],
        "author": {
            "id": author_row["id"],
            "username": author_row["username"],
            "display_name": author_row["display_name"],
            "avatar_url": author_row["avatar_url"] or f"/api/avatar/{author_row['username']}",
            "verified": bool(author_row["verified"]),
            "is_pinned": author_row["pinned_post_id"] == pid,
        },
        "likes_count": likes_count,
        "reposts_count": reposts_count + quotes_count,
        "replies_count": replies_count,
        "liked": liked,
        "reposted": reposted,
        "bookmarked": bookmarked,
        "poll": serialize_poll(conn, pid, viewer_id),
        "reposted_by": reposted_by,
    }


def create_notification(conn, recipient_id, actor_id, ntype, post_id=None):
    if not recipient_id or recipient_id == actor_id:
        return
    conn.execute(
        """
        INSERT INTO notifications (recipient_id, actor_id, type, post_id, is_read, created_at)
        VALUES (?, ?, ?, ?, 0, ?)
        """,
        (recipient_id, actor_id, ntype, post_id, utc_now_iso()),
    )


def notify_mentions(conn, actor_id, post_id, content):
    handles = set(m.lower() for m in re.findall(r"@([A-Za-z0-9_]{2,30})", content or ""))
    for h in handles:
        u = conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (h,)).fetchone()
        if u:
            create_notification(conn, u["id"], actor_id, "mention", post_id)


# -------------------- Web Page & SVG Identity --------------------


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/avatar/<username>")
def avatar_svg(username):
    palettes = [
        ("#1d9bf0", "#0b5cab"),
        ("#794bc4", "#4c2889"),
        ("#00ba7c", "#00754e"),
        ("#f91880", "#a60d53"),
        ("#ff7a00", "#b84e00"),
        ("#ffd400", "#b88a00"),
    ]
    digest = int(hashlib.md5(username.encode("utf-8")).hexdigest(), 16)
    c1, c2 = palettes[digest % len(palettes)]
    initials = "".join(part[0].upper() for part in re.split(r"[_\-\s]+", username) if part)[:2] or "WY"
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120">
      <defs>
        <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="{c1}"/>
          <stop offset="100%" stop-color="{c2}"/>
        </linearGradient>
      </defs>
      <rect width="120" height="120" rx="60" fill="url(#g)"/>
      <text x="50%" y="54%" dominant-baseline="middle" text-anchor="middle"
            fill="#ffffff" font-family="system-ui,-apple-system,sans-serif"
            font-weight="700" font-size="44">{initials}</text>
    </svg>"""
    return Response(svg, mimetype="image/svg+xml")


@app.route("/api/banner/<username>")
def banner_svg(username):
    palettes = [
        ("#0f2027", "#203a43", "#1d9bf0"),
        ("#1f1135", "#3b1d60", "#794bc4"),
        ("#0c2b22", "#134e3e", "#00ba7c"),
        ("#2d0f22", "#59183e", "#f91880"),
        ("#2b1908", "#57320d", "#ff7a00"),
    ]
    digest = int(hashlib.md5(username.encode("utf-8")).hexdigest(), 16)
    c1, c2, c3 = palettes[digest % len(palettes)]
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 200" preserveAspectRatio="none">
      <defs>
        <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="{c1}"/>
          <stop offset="60%" stop-color="{c2}"/>
          <stop offset="100%" stop-color="{c3}"/>
        </linearGradient>
      </defs>
      <rect width="600" height="200" fill="url(#bg)"/>
      <circle cx="520" cy="40" r="90" fill="#ffffff" fill-opacity="0.06"/>
      <circle cx="90" cy="170" r="70" fill="#ffffff" fill-opacity="0.05"/>
    </svg>"""
    return Response(svg, mimetype="image/svg+xml")


# -------------------- Authentication --------------------


@app.route("/api/auth/me")
def auth_me():
    uid = current_user_id()
    if not uid:
        return jsonify({"user": None})
    conn = get_db()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not row:
        session.pop("user_id", None)
        conn.close()
        return jsonify({"user": None})
    user_data = serialize_user(conn, row, viewer_id=uid)
    unread_notif = conn.execute(
        "SELECT COUNT(*) AS c FROM notifications WHERE recipient_id = ? AND is_read = 0", (uid,)
    ).fetchone()["c"]
    unread_dm = conn.execute(
        "SELECT COUNT(*) AS c FROM messages WHERE recipient_id = ? AND is_read = 0", (uid,)
    ).fetchone()["c"]
    conn.close()
    user_data["unread_notifications"] = unread_notif
    user_data["unread_messages"] = unread_dm
    return jsonify({"user": user_data})


@app.route("/api/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    username = re.sub(r"[^a-zA-Z0-9_]", "", (data.get("username") or "").strip().lstrip("@")).lower()
    display_name = (data.get("display_name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if len(username) < 3 or len(username) > 20:
        return jsonify({"error": "Username must be 3-20 characters (letters, numbers, underscore)."}), 400
    if not display_name:
        return jsonify({"error": "Display name is required."}), 400
    if "@" not in email:
        return jsonify({"error": "Valid email is required."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters."}), 400

    conn = get_db()
    existing = conn.execute(
        "SELECT id FROM users WHERE LOWER(username) = ? OR LOWER(email) = ?", (username, email)
    ).fetchone()
    if existing:
        conn.close()
        return jsonify({"error": "Username or email is already taken."}), 409

    cur = conn.execute(
        """
        INSERT INTO users (username, display_name, email, password_hash, bio, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (username, display_name[:50], email, generate_password_hash(password), "New on We Y!", utc_now_iso()),
    )
    uid = cur.lastrowid

    # Auto-follow We Y official so feed isn't empty
    official = conn.execute("SELECT id FROM users WHERE username = 'wey_official'").fetchone()
    if official:
        conn.execute(
            "INSERT OR IGNORE INTO follows (follower_id, following_id, created_at) VALUES (?, ?, ?)",
            (uid, official["id"], utc_now_iso()),
        )
    conn.commit()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    user_data = serialize_user(conn, row, viewer_id=uid)
    conn.close()
    session["user_id"] = uid
    return jsonify({"user": user_data}), 201


@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    identifier = (data.get("identifier") or "").strip().lstrip("@").lower()
    password = data.get("password") or ""

    conn = get_db()
    row = conn.execute(
        "SELECT * FROM users WHERE LOWER(username) = ? OR LOWER(email) = ?", (identifier, identifier)
    ).fetchone()
    if not row or not check_password_hash(row["password_hash"], password):
        conn.close()
        return jsonify({"error": "Invalid username/email or password."}), 401

    session["user_id"] = row["id"]
    user_data = serialize_user(conn, row, viewer_id=row["id"])
    conn.close()
    return jsonify({"user": user_data})


@app.route("/api/auth/demo", methods=["POST"])
def demo_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "alex_dev").strip().lower()
    conn = get_db()
    row = conn.execute("SELECT * FROM users WHERE LOWER(username) = ?", (username,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Demo user not found."}), 404
    session["user_id"] = row["id"]
    user_data = serialize_user(conn, row, viewer_id=row["id"])
    conn.close()
    return jsonify({"user": user_data})


@app.route("/api/auth/logout", methods=["POST"])
def logout():
    session.pop("user_id", None)
    return jsonify({"ok": True})


# -------------------- Feed & Posts --------------------


@app.route("/api/feed")
def get_feed():
    tab = request.args.get("tab", "for_you")
    uid = current_user_id()
    conn = get_db()

    if tab == "following" and uid:
        # Include posts and reposts from people user follows + user's own posts
        rows = conn.execute(
            """
            SELECT p.*, NULL AS reposter_name, p.created_at AS sort_ts
            FROM posts p
            WHERE p.reply_to_id IS NULL
              AND (p.user_id = ? OR p.user_id IN (SELECT following_id FROM follows WHERE follower_id = ?))
            UNION ALL
            SELECT p.*, u.display_name AS reposter_name, r.created_at AS sort_ts
            FROM reposts r
            JOIN posts p ON r.post_id = p.id
            JOIN users u ON r.user_id = u.id
            WHERE p.reply_to_id IS NULL
              AND r.user_id IN (SELECT following_id FROM follows WHERE follower_id = ?)
            ORDER BY sort_ts DESC
            LIMIT 60
            """,
            (uid, uid, uid),
        ).fetchall()
        seen = set()
        items = []
        for r in rows:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            items.append(serialize_post(conn, r, viewer_id=uid, reposted_by=r["reposter_name"]))
    else:
        rows = conn.execute(
            """
            SELECT p.*,
              (
                (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) * 3 +
                (SELECT COUNT(*) FROM reposts rp WHERE rp.post_id = p.id) * 4 +
                (SELECT COUNT(*) FROM posts c WHERE c.reply_to_id = p.id) * 2
              ) AS score
            FROM posts p
            WHERE p.reply_to_id IS NULL
            ORDER BY p.created_at DESC, score DESC
            LIMIT 60
            """
        ).fetchall()
        items = [serialize_post(conn, r, viewer_id=uid) for r in rows]

    conn.close()
    return jsonify({"posts": items})


@app.route("/api/posts", methods=["POST"])
@login_required
def create_post():
    uid = current_user_id()
    media_url = ""
    media_type = ""
    poll_options = []
    poll_hours = 24

    if request.content_type and "multipart/form-data" in request.content_type:
        content = (request.form.get("content") or "").strip()
        reply_to_id = request.form.get("reply_to_id") or None
        quote_of_id = request.form.get("quote_of_id") or None
        reply_policy = request.form.get("reply_policy") or "everyone"
        if "media" in request.files:
            saved = save_uploaded_file(request.files["media"], prefix="post")
            if saved:
                media_url = saved
                media_type = "image"
        raw_opts = request.form.getlist("poll_options")
        poll_options = [o.strip() for o in raw_opts if o.strip()]
        try:
            poll_hours = max(1, min(168, int(request.form.get("poll_hours") or 24)))
        except ValueError:
            poll_hours = 24
    else:
        data = request.get_json(silent=True) or {}
        content = (data.get("content") or "").strip()
        reply_to_id = data.get("reply_to_id")
        quote_of_id = data.get("quote_of_id")
        reply_policy = data.get("reply_policy") or "everyone"
        poll_options = [str(o).strip() for o in (data.get("poll_options") or []) if str(o).strip()]
        try:
            poll_hours = max(1, min(168, int(data.get("poll_hours") or 24)))
        except (ValueError, TypeError):
            poll_hours = 24

    if not content and not media_url and not quote_of_id:
        return jsonify({"error": "Post cannot be empty."}), 400
    if len(content) > 280:
        return jsonify({"error": "Post exceeds 280 characters."}), 400
    if reply_policy not in ("everyone", "following", "mentioned"):
        reply_policy = "everyone"

    conn = get_db()
    reply_to_id = int(reply_to_id) if reply_to_id else None
    quote_of_id = int(quote_of_id) if quote_of_id else None

    if reply_to_id:
        parent = conn.execute("SELECT * FROM posts WHERE id = ?", (reply_to_id,)).fetchone()
        if not parent:
            conn.close()
            return jsonify({"error": "Parent post not found."}), 404
        # Enforce reply policy
        if parent["user_id"] != uid:
            if parent["reply_policy"] == "following":
                follows = conn.execute(
                    "SELECT 1 FROM follows WHERE follower_id = ? AND following_id = ?",
                    (parent["user_id"], uid),
                ).fetchone()
                if not follows:
                    conn.close()
                    return jsonify({"error": "Only accounts the author follows can reply to this post."}), 403
            elif parent["reply_policy"] == "mentioned":
                author_me = conn.execute("SELECT username FROM users WHERE id = ?", (uid,)).fetchone()
                if f"@{author_me['username'].lower()}" not in parent["content"].lower():
                    conn.close()
                    return jsonify({"error": "Only mentioned accounts can reply to this post."}), 403

    cur = conn.execute(
        """
        INSERT INTO posts (user_id, content, media_url, media_type, reply_to_id, quote_of_id, reply_policy, views_count, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
        """,
        (uid, content, media_url, media_type, reply_to_id, quote_of_id, reply_policy, utc_now_iso()),
    )
    post_id = cur.lastrowid
    index_hashtags(conn, post_id, content)

    if len(poll_options) >= 2:
        expires = (datetime.now(timezone.utc) + timedelta(hours=poll_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        p_cur = conn.execute("INSERT INTO polls (post_id, expires_at) VALUES (?, ?)", (post_id, expires))
        poll_id = p_cur.lastrowid
        for idx, opt in enumerate(poll_options[:4]):
            conn.execute(
                "INSERT INTO poll_options (poll_id, label, position) VALUES (?, ?, ?)",
                (poll_id, opt[:50], idx),
            )

    if reply_to_id:
        parent = conn.execute("SELECT user_id FROM posts WHERE id = ?", (reply_to_id,)).fetchone()
        if parent:
            create_notification(conn, parent["user_id"], uid, "reply", post_id)
    if quote_of_id:
        quoted = conn.execute("SELECT user_id FROM posts WHERE id = ?", (quote_of_id,)).fetchone()
        if quoted:
            create_notification(conn, quoted["user_id"], uid, "quote", post_id)

    notify_mentions(conn, uid, post_id, content)
    conn.commit()
    row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    result = serialize_post(conn, row, viewer_id=uid)
    conn.close()
    return jsonify({"post": result}), 201


@app.route("/api/posts/<int:post_id>")
def get_post_detail(post_id):
    uid = current_user_id()
    conn = get_db()
    row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Post not found"}), 404

    conn.execute("UPDATE posts SET views_count = views_count + 1 WHERE id = ?", (post_id,))
    conn.commit()
    row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()

    # Walk up parent chain
    ancestors = []
    curr_parent_id = row["reply_to_id"]
    depth = 0
    while curr_parent_id and depth < 10:
        p_row = conn.execute("SELECT * FROM posts WHERE id = ?", (curr_parent_id,)).fetchone()
        if not p_row:
            break
        ancestors.insert(0, serialize_post(conn, p_row, viewer_id=uid))
        curr_parent_id = p_row["reply_to_id"]
        depth += 1

    post_data = serialize_post(conn, row, viewer_id=uid)
    reply_rows = conn.execute(
        "SELECT * FROM posts WHERE reply_to_id = ? ORDER BY created_at ASC", (post_id,)
    ).fetchall()
    replies = [serialize_post(conn, r, viewer_id=uid) for r in reply_rows]
    conn.close()
    return jsonify({"ancestors": ancestors, "post": post_data, "replies": replies})


@app.route("/api/posts/<int:post_id>", methods=["DELETE"])
@login_required
def delete_post(post_id):
    uid = current_user_id()
    conn = get_db()
    row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Post not found"}), 404
    if row["user_id"] != uid:
        conn.close()
        return jsonify({"error": "Unauthorized"}), 403
    conn.execute("UPDATE users SET pinned_post_id = NULL WHERE id = ? AND pinned_post_id = ?", (uid, post_id))
    conn.execute("DELETE FROM posts WHERE id = ?", (post_id,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/posts/<int:post_id>/pin", methods=["POST"])
@login_required
def toggle_pin_post(post_id):
    uid = current_user_id()
    conn = get_db()
    row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    if not row or row["user_id"] != uid:
        conn.close()
        return jsonify({"error": "Post not found or unauthorized"}), 404
    user = conn.execute("SELECT pinned_post_id FROM users WHERE id = ?", (uid,)).fetchone()
    new_pin = None if user["pinned_post_id"] == post_id else post_id
    conn.execute("UPDATE users SET pinned_post_id = ? WHERE id = ?", (new_pin, uid))
    conn.commit()
    conn.close()
    return jsonify({"pinned": new_pin == post_id})


@app.route("/api/posts/<int:post_id>/like", methods=["POST"])
@login_required
def toggle_like(post_id):
    uid = current_user_id()
    conn = get_db()
    post = conn.execute("SELECT user_id FROM posts WHERE id = ?", (post_id,)).fetchone()
    if not post:
        conn.close()
        return jsonify({"error": "Post not found"}), 404

    exists = conn.execute("SELECT 1 FROM likes WHERE user_id = ? AND post_id = ?", (uid, post_id)).fetchone()
    if exists:
        conn.execute("DELETE FROM likes WHERE user_id = ? AND post_id = ?", (uid, post_id))
        liked = False
    else:
        conn.execute(
            "INSERT INTO likes (user_id, post_id, created_at) VALUES (?, ?, ?)",
            (uid, post_id, utc_now_iso()),
        )
        liked = True
        create_notification(conn, post["user_id"], uid, "like", post_id)
    conn.commit()
    count = conn.execute("SELECT COUNT(*) AS c FROM likes WHERE post_id = ?", (post_id,)).fetchone()["c"]
    conn.close()
    return jsonify({"liked": liked, "likes_count": count})


@app.route("/api/posts/<int:post_id>/repost", methods=["POST"])
@login_required
def toggle_repost(post_id):
    uid = current_user_id()
    conn = get_db()
    post = conn.execute("SELECT user_id FROM posts WHERE id = ?", (post_id,)).fetchone()
    if not post:
        conn.close()
        return jsonify({"error": "Post not found"}), 404

    exists = conn.execute("SELECT 1 FROM reposts WHERE user_id = ? AND post_id = ?", (uid, post_id)).fetchone()
    if exists:
        conn.execute("DELETE FROM reposts WHERE user_id = ? AND post_id = ?", (uid, post_id))
        reposted = False
    else:
        conn.execute(
            "INSERT INTO reposts (user_id, post_id, created_at) VALUES (?, ?, ?)",
            (uid, post_id, utc_now_iso()),
        )
        reposted = True
        create_notification(conn, post["user_id"], uid, "repost", post_id)
    conn.commit()
    rp_count = conn.execute("SELECT COUNT(*) AS c FROM reposts WHERE post_id = ?", (post_id,)).fetchone()["c"]
    q_count = conn.execute("SELECT COUNT(*) AS c FROM posts WHERE quote_of_id = ?", (post_id,)).fetchone()["c"]
    conn.close()
    return jsonify({"reposted": reposted, "reposts_count": rp_count + q_count})


@app.route("/api/posts/<int:post_id>/bookmark", methods=["POST"])
@login_required
def toggle_bookmark(post_id):
    uid = current_user_id()
    conn = get_db()
    exists = conn.execute("SELECT 1 FROM bookmarks WHERE user_id = ? AND post_id = ?", (uid, post_id)).fetchone()
    if exists:
        conn.execute("DELETE FROM bookmarks WHERE user_id = ? AND post_id = ?", (uid, post_id))
        bookmarked = False
    else:
        conn.execute(
            "INSERT INTO bookmarks (user_id, post_id, created_at) VALUES (?, ?, ?)",
            (uid, post_id, utc_now_iso()),
        )
        bookmarked = True
    conn.commit()
    conn.close()
    return jsonify({"bookmarked": bookmarked})


@app.route("/api/polls/<int:poll_id>/vote", methods=["POST"])
@login_required
def vote_poll(poll_id):
    uid = current_user_id()
    data = request.get_json(silent=True) or {}
    option_id = data.get("option_id")
    if not option_id:
        return jsonify({"error": "option_id required"}), 400

    conn = get_db()
    poll = conn.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
    if not poll:
        conn.close()
        return jsonify({"error": "Poll not found"}), 404
    if poll["expires_at"] <= utc_now_iso():
        conn.close()
        return jsonify({"error": "Poll has expired"}), 400

    opt = conn.execute(
        "SELECT id FROM poll_options WHERE id = ? AND poll_id = ?", (option_id, poll_id)
    ).fetchone()
    if not opt:
        conn.close()
        return jsonify({"error": "Invalid option"}), 400

    existing = conn.execute(
        "SELECT 1 FROM poll_votes WHERE poll_id = ? AND user_id = ?", (poll_id, uid)
    ).fetchone()
    if existing:
        conn.close()
        return jsonify({"error": "Already voted"}), 400

    conn.execute(
        "INSERT INTO poll_votes (poll_id, option_id, user_id, created_at) VALUES (?, ?, ?, ?)",
        (poll_id, option_id, uid, utc_now_iso()),
    )
    conn.commit()
    updated = serialize_poll(conn, poll["post_id"], viewer_id=uid)
    conn.close()
    return jsonify({"poll": updated})


# -------------------- Trends, Explore & Search --------------------


@app.route("/api/trends")
def get_trends():
    conn = get_db()
    rows = conn.execute(
        """
        SELECT h.tag, COUNT(ph.post_id) AS post_count
        FROM hashtags h
        JOIN post_hashtags ph ON h.id = ph.hashtag_id
        GROUP BY h.id
        ORDER BY post_count DESC, h.tag ASC
        LIMIT 8
        """
    ).fetchall()
    conn.close()
    category_map = {
        "wey": "Technology · Trending",
        "devlife": "Software · Trending",
        "python": "Programming · Trending",
        "technews": "News · Trending",
        "opensource": "Tech · Trending",
        "sports": "Sports · Trending",
        "matchday": "Cricket · Live",
        "hellowey": "Community · Trending",
    }
    trends = []
    for r in rows:
        t = r["tag"]
        trends.append(
            {
                "tag": f"#{t}",
                "query": f"#{t}",
                "category": category_map.get(t, "Trending on We Y"),
                "post_count": r["post_count"],
            }
        )
    return jsonify({"trends": trends})


@app.route("/api/explore")
def explore():
    category = request.args.get("category", "for_you").lower()
    uid = current_user_id()
    conn = get_db()

    tag_filters = {
        "news": ("technews", "opensource"),
        "sports": ("sports", "matchday"),
        "entertainment": ("hellowey", "wey"),
    }

    if category in tag_filters:
        tags = tag_filters[category]
        placeholders = ",".join("?" for _ in tags)
        rows = conn.execute(
            f"""
            SELECT DISTINCT p.*
            FROM posts p
            JOIN post_hashtags ph ON p.id = ph.post_id
            JOIN hashtags h ON ph.hashtag_id = h.id
            WHERE h.tag IN ({placeholders}) AND p.reply_to_id IS NULL
            ORDER BY p.created_at DESC
            LIMIT 40
            """,
            tags,
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT p.*,
              (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) +
              (SELECT COUNT(*) FROM reposts r WHERE r.post_id = p.id) * 2 AS engagement
            FROM posts p
            WHERE p.reply_to_id IS NULL
            ORDER BY engagement DESC, p.created_at DESC
            LIMIT 40
            """
        ).fetchall()

    posts = [serialize_post(conn, r, viewer_id=uid) for r in rows]
    conn.close()
    return jsonify({"posts": posts})


@app.route("/api/search")
def search():
    q = (request.args.get("q") or "").strip()
    stype = request.args.get("type", "top")
    uid = current_user_id()
    if not q:
        return jsonify({"posts": [], "users": []})

    conn = get_db()
    like_q = f"%{q}%"
    handle_q = f"%{q.lstrip('@')}%"
    user_rows = conn.execute(
        """
        SELECT * FROM users
        WHERE LOWER(username) LIKE LOWER(?) OR LOWER(display_name) LIKE LOWER(?) OR LOWER(bio) LIKE LOWER(?)
        LIMIT 20
        """,
        (handle_q, like_q, like_q),
    ).fetchall()
    users = [serialize_user(conn, u, viewer_id=uid) for u in user_rows]

    order_clause = "p.created_at DESC" if stype == "latest" else "p.views_count DESC, p.created_at DESC"
    post_rows = conn.execute(
        f"""
        SELECT p.* FROM posts p
        JOIN users u ON p.user_id = u.id
        WHERE LOWER(p.content) LIKE LOWER(?)
           OR LOWER(u.username) LIKE LOWER(?)
           OR LOWER(u.display_name) LIKE LOWER(?)
        ORDER BY {order_clause}
        LIMIT 40
        """,
        (like_q, handle_q, like_q),
    ).fetchall()
    posts = [serialize_post(conn, p, viewer_id=uid) for p in post_rows]
    conn.close()
    return jsonify({"posts": posts, "users": users})


# -------------------- Users & Profiles --------------------


@app.route("/api/users/suggestions")
def user_suggestions():
    uid = current_user_id()
    conn = get_db()
    if uid:
        rows = conn.execute(
            """
            SELECT * FROM users
            WHERE id != ?
              AND id NOT IN (SELECT following_id FROM follows WHERE follower_id = ?)
            ORDER BY verified DESC, id ASC
            LIMIT 4
            """,
            (uid, uid),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM users ORDER BY verified DESC, id ASC LIMIT 4").fetchall()
    users = [serialize_user(conn, r, viewer_id=uid) for r in rows]
    conn.close()
    return jsonify({"users": users})


@app.route("/api/users/<username>")
def get_user_profile(username):
    uid = current_user_id()
    conn = get_db()
    row = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "User not found"}), 404
    user_data = serialize_user(conn, row, viewer_id=uid)
    conn.close()
    return jsonify({"user": user_data})


@app.route("/api/users/<username>/posts")
def get_user_posts(username):
    tab = request.args.get("tab", "posts")
    uid = current_user_id()
    conn = get_db()
    u = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
    if not u:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    target_id = u["id"]
    if tab == "replies":
        rows = conn.execute(
            "SELECT * FROM posts WHERE user_id = ? ORDER BY created_at DESC LIMIT 50", (target_id,)
        ).fetchall()
        posts = [serialize_post(conn, r, viewer_id=uid) for r in rows]
    elif tab == "media":
        rows = conn.execute(
            "SELECT * FROM posts WHERE user_id = ? AND media_url != '' ORDER BY created_at DESC LIMIT 50",
            (target_id,),
        ).fetchall()
        posts = [serialize_post(conn, r, viewer_id=uid) for r in rows]
    elif tab == "likes":
        rows = conn.execute(
            """
            SELECT p.* FROM likes l
            JOIN posts p ON l.post_id = p.id
            WHERE l.user_id = ?
            ORDER BY l.created_at DESC LIMIT 50
            """,
            (target_id,),
        ).fetchall()
        posts = [serialize_post(conn, r, viewer_id=uid) for r in rows]
    else:
        rows = conn.execute(
            """
            SELECT p.*, NULL AS reposter_name, p.created_at AS sort_ts
            FROM posts p
            WHERE p.user_id = ? AND p.reply_to_id IS NULL
            UNION ALL
            SELECT p.*, u2.display_name AS reposter_name, r.created_at AS sort_ts
            FROM reposts r
            JOIN posts p ON r.post_id = p.id
            JOIN users u2 ON r.user_id = u2.id
            WHERE r.user_id = ?
            ORDER BY sort_ts DESC LIMIT 50
            """,
            (target_id, target_id),
        ).fetchall()
        seen = set()
        posts = []
        for r in rows:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            posts.append(serialize_post(conn, r, viewer_id=uid, reposted_by=r["reposter_name"]))
        # Float pinned post to top
        pinned_id = u["pinned_post_id"]
        if pinned_id:
            posts.sort(key=lambda p: 0 if p["id"] == pinned_id else 1)

    conn.close()
    return jsonify({"posts": posts})


@app.route("/api/users/<username>/connections")
def get_user_connections(username):
    ctype = request.args.get("type", "followers")
    uid = current_user_id()
    conn = get_db()
    u = conn.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
    if not u:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    if ctype == "following":
        rows = conn.execute(
            "SELECT u.* FROM follows f JOIN users u ON f.following_id = u.id WHERE f.follower_id = ?",
            (u["id"],),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT u.* FROM follows f JOIN users u ON f.follower_id = u.id WHERE f.following_id = ?",
            (u["id"],),
        ).fetchall()
    users = [serialize_user(conn, r, viewer_id=uid) for r in rows]
    conn.close()
    return jsonify({"users": users})


@app.route("/api/users/<username>/follow", methods=["POST"])
@login_required
def toggle_follow(username):
    uid = current_user_id()
    conn = get_db()
    target = conn.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
    if not target:
        conn.close()
        return jsonify({"error": "User not found"}), 404
    if target["id"] == uid:
        conn.close()
        return jsonify({"error": "Cannot follow yourself"}), 400

    exists = conn.execute(
        "SELECT 1 FROM follows WHERE follower_id = ? AND following_id = ?", (uid, target["id"])
    ).fetchone()
    if exists:
        conn.execute(
            "DELETE FROM follows WHERE follower_id = ? AND following_id = ?", (uid, target["id"])
        )
        following = False
    else:
        conn.execute(
            "INSERT INTO follows (follower_id, following_id, created_at) VALUES (?, ?, ?)",
            (uid, target["id"], utc_now_iso()),
        )
        following = True
        create_notification(conn, target["id"], uid, "follow")

    conn.commit()
    followers_count = conn.execute(
        "SELECT COUNT(*) AS c FROM follows WHERE following_id = ?", (target["id"],)
    ).fetchone()["c"]
    conn.close()
    return jsonify({"following": following, "followers_count": followers_count})


@app.route("/api/profile", methods=["PUT"])
@login_required
def update_profile():
    uid = current_user_id()
    conn = get_db()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

    if request.content_type and "multipart/form-data" in request.content_type:
        display_name = (request.form.get("display_name") or row["display_name"]).strip()[:50]
        bio = (request.form.get("bio") if "bio" in request.form else row["bio"]).strip()[:160]
        location = (request.form.get("location") if "location" in request.form else row["location"]).strip()[:40]
        website = (request.form.get("website") if "website" in request.form else row["website"]).strip()[:100]
        avatar_url = row["avatar_url"]
        banner_url = row["banner_url"]
        if "avatar" in request.files:
            saved = save_uploaded_file(request.files["avatar"], prefix="avatar")
            if saved:
                avatar_url = saved
        if "banner" in request.files:
            saved = save_uploaded_file(request.files["banner"], prefix="banner")
            if saved:
                banner_url = saved
    else:
        data = request.get_json(silent=True) or {}
        display_name = (data.get("display_name") or row["display_name"]).strip()[:50]
        bio = (data.get("bio") if "bio" in data else row["bio"]).strip()[:160]
        location = (data.get("location") if "location" in data else row["location"]).strip()[:40]
        website = (data.get("website") if "website" in data else row["website"]).strip()[:100]
        avatar_url = row["avatar_url"]
        banner_url = row["banner_url"]

    if not display_name:
        display_name = row["display_name"]

    conn.execute(
        """
        UPDATE users SET display_name = ?, bio = ?, location = ?, website = ?, avatar_url = ?, banner_url = ?
        WHERE id = ?
        """,
        (display_name, bio, location, website, avatar_url, banner_url, uid),
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    user_data = serialize_user(conn, updated, viewer_id=uid)
    conn.close()
    return jsonify({"user": user_data})


# -------------------- Bookmarks --------------------


@app.route("/api/bookmarks", methods=["GET"])
@login_required
def get_bookmarks():
    uid = current_user_id()
    conn = get_db()
    rows = conn.execute(
        """
        SELECT p.* FROM bookmarks b
        JOIN posts p ON b.post_id = p.id
        WHERE b.user_id = ?
        ORDER BY b.created_at DESC
        """,
        (uid,),
    ).fetchall()
    posts = [serialize_post(conn, r, viewer_id=uid) for r in rows]
    conn.close()
    return jsonify({"posts": posts})


@app.route("/api/bookmarks", methods=["DELETE"])
@login_required
def clear_bookmarks():
    uid = current_user_id()
    conn = get_db()
    conn.execute("DELETE FROM bookmarks WHERE user_id = ?", (uid,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


# -------------------- Notifications --------------------


@app.route("/api/notifications")
@login_required
def get_notifications():
    uid = current_user_id()
    nfilter = request.args.get("filter", "all")
    conn = get_db()
    where_extra = "AND n.type IN ('mention', 'reply')" if nfilter == "mentions" else ""
    rows = conn.execute(
        f"""
        SELECT n.*, u.username AS actor_username, u.display_name AS actor_display_name,
               u.avatar_url AS actor_avatar_url, u.verified AS actor_verified,
               p.content AS post_content
        FROM notifications n
        JOIN users u ON n.actor_id = u.id
        LEFT JOIN posts p ON n.post_id = p.id
        WHERE n.recipient_id = ? {where_extra}
        ORDER BY n.created_at DESC
        LIMIT 50
        """,
        (uid,),
    ).fetchall()
    items = []
    for r in rows:
        items.append(
            {
                "id": r["id"],
                "type": r["type"],
                "post_id": r["post_id"],
                "post_content": r["post_content"],
                "is_read": bool(r["is_read"]),
                "created_at": r["created_at"],
                "actor": {
                    "username": r["actor_username"],
                    "display_name": r["actor_display_name"],
                    "avatar_url": r["actor_avatar_url"] or f"/api/avatar/{r['actor_username']}",
                    "verified": bool(r["actor_verified"]),
                },
            }
        )
    conn.close()
    return jsonify({"notifications": items})


@app.route("/api/notifications/read", methods=["POST"])
@login_required
def mark_notifications_read():
    uid = current_user_id()
    conn = get_db()
    conn.execute("UPDATE notifications SET is_read = 1 WHERE recipient_id = ?", (uid,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


# -------------------- Direct Messages --------------------


@app.route("/api/messages/conversations")
@login_required
def list_dm_conversations():
    uid = current_user_id()
    conn = get_db()
    rows = conn.execute(
        """
        SELECT m.*,
               CASE WHEN m.sender_id = ? THEN m.recipient_id ELSE m.sender_id END AS peer_id
        FROM messages m
        WHERE m.sender_id = ? OR m.recipient_id = ?
        ORDER BY m.created_at DESC
        """,
        (uid, uid, uid),
    ).fetchall()

    seen_peers = set()
    conversations = []
    for r in rows:
        pid = r["peer_id"]
        if pid in seen_peers:
            continue
        seen_peers.add(pid)
        peer = conn.execute("SELECT * FROM users WHERE id = ?", (pid,)).fetchone()
        unread = conn.execute(
            "SELECT COUNT(*) AS c FROM messages WHERE sender_id = ? AND recipient_id = ? AND is_read = 0",
            (pid, uid),
        ).fetchone()["c"]
        conversations.append(
            {
                "peer": {
                    "id": peer["id"],
                    "username": peer["username"],
                    "display_name": peer["display_name"],
                    "avatar_url": peer["avatar_url"] or f"/api/avatar/{peer['username']}",
                    "verified": bool(peer["verified"]),
                },
                "last_message": r["content"],
                "last_at": r["created_at"],
                "unread_count": unread,
            }
        )
    conn.close()
    return jsonify({"conversations": conversations})


@app.route("/api/messages/<username>", methods=["GET"])
@login_required
def get_dm_thread(username):
    uid = current_user_id()
    conn = get_db()
    peer = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
    if not peer:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    conn.execute(
        "UPDATE messages SET is_read = 1 WHERE sender_id = ? AND recipient_id = ? AND is_read = 0",
        (peer["id"], uid),
    )
    conn.commit()
    rows = conn.execute(
        """
        SELECT * FROM messages
        WHERE (sender_id = ? AND recipient_id = ?) OR (sender_id = ? AND recipient_id = ?)
        ORDER BY created_at ASC
        """,
        (uid, peer["id"], peer["id"], uid),
    ).fetchall()
    msgs = [
        {
            "id": m["id"],
            "sender_id": m["sender_id"],
            "recipient_id": m["recipient_id"],
            "is_mine": m["sender_id"] == uid,
            "content": m["content"],
            "created_at": m["created_at"],
        }
        for m in rows
    ]
    peer_data = serialize_user(conn, peer, viewer_id=uid)
    conn.close()
    return jsonify({"peer": peer_data, "messages": msgs})


@app.route("/api/messages/<username>", methods=["POST"])
@login_required
def send_dm(username):
    uid = current_user_id()
    data = request.get_json(silent=True) or {}
    content = (data.get("content") or "").strip()
    if not content:
        return jsonify({"error": "Message cannot be empty"}), 400

    conn = get_db()
    peer = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
    if not peer:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    ts = utc_now_iso()
    cur = conn.execute(
        "INSERT INTO messages (sender_id, recipient_id, content, is_read, created_at) VALUES (?, ?, ?, 0, ?)",
        (uid, peer["id"], content[:1000], ts),
    )
    conn.commit()
    msg_id = cur.lastrowid
    conn.close()
    return (
        jsonify(
            {
                "message": {
                    "id": msg_id,
                    "sender_id": uid,
                    "recipient_id": peer["id"],
                    "is_mine": True,
                    "content": content[:1000],
                    "created_at": ts,
                }
            }
        ),
        201,
    )


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=True)
