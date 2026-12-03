import os
import sqlite3
from datetime import datetime, timedelta, timezone
from werkzeug.security import generate_password_hash

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wey.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def utc_now_iso(offset_minutes=0):
    dt = datetime.now(timezone.utc) + timedelta(minutes=offset_minutes)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    bio TEXT DEFAULT '',
    location TEXT DEFAULT '',
    website TEXT DEFAULT '',
    avatar_url TEXT DEFAULT '',
    banner_url TEXT DEFAULT '',
    verified INTEGER DEFAULT 0,
    pinned_post_id INTEGER DEFAULT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS follows (
    follower_id INTEGER NOT NULL,
    following_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (follower_id, following_id),
    FOREIGN KEY (follower_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (following_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    media_url TEXT DEFAULT '',
    media_type TEXT DEFAULT '',
    reply_to_id INTEGER DEFAULT NULL,
    quote_of_id INTEGER DEFAULT NULL,
    reply_policy TEXT DEFAULT 'everyone',
    views_count INTEGER DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (reply_to_id) REFERENCES posts(id) ON DELETE CASCADE,
    FOREIGN KEY (quote_of_id) REFERENCES posts(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS likes (
    user_id INTEGER NOT NULL,
    post_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, post_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reposts (
    user_id INTEGER NOT NULL,
    post_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, post_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS bookmarks (
    user_id INTEGER NOT NULL,
    post_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, post_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS polls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER UNIQUE NOT NULL,
    expires_at TEXT NOT NULL,
    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS poll_options (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    poll_id INTEGER NOT NULL,
    label TEXT NOT NULL,
    position INTEGER NOT NULL,
    FOREIGN KEY (poll_id) REFERENCES polls(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS poll_votes (
    poll_id INTEGER NOT NULL,
    option_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (poll_id, user_id),
    FOREIGN KEY (poll_id) REFERENCES polls(id) ON DELETE CASCADE,
    FOREIGN KEY (option_id) REFERENCES poll_options(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipient_id INTEGER NOT NULL,
    actor_id INTEGER NOT NULL,
    type TEXT NOT NULL, -- 'like', 'repost', 'reply', 'follow', 'mention', 'quote'
    post_id INTEGER DEFAULT NULL,
    is_read INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (recipient_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (actor_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id INTEGER NOT NULL,
    recipient_id INTEGER NOT NULL,
    content TEXT NOT NULL,
    is_read INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (sender_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (recipient_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS hashtags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tag TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS post_hashtags (
    post_id INTEGER NOT NULL,
    hashtag_id INTEGER NOT NULL,
    PRIMARY KEY (post_id, hashtag_id),
    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE,
    FOREIGN KEY (hashtag_id) REFERENCES hashtags(id) ON DELETE CASCADE
);
"""


def index_hashtags(conn, post_id, content):
    import re
    tags = set(
        m.lower()
        for m in re.findall(r"(?<![&\w])#([A-Za-z][A-Za-z0-9_]{0,49})", content or "")
    )
    for tag in tags:
        conn.execute("INSERT OR IGNORE INTO hashtags (tag) VALUES (?)", (tag,))
        row = conn.execute("SELECT id FROM hashtags WHERE tag = ?", (tag,)).fetchone()
        if row:
            conn.execute(
                "INSERT OR IGNORE INTO post_hashtags (post_id, hashtag_id) VALUES (?, ?)",
                (post_id, row["id"]),
            )


def init_db():
    conn = get_db()
    conn.executescript(SCHEMA_SQL)
    conn.commit()

    count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    if count == 0:
        seed_data(conn)
    conn.close()


def seed_data(conn):
    demo_pw = generate_password_hash("wey12345")
    users = [
        (
            "wey_official",
            "We Y",
            "official@wey.app",
            demo_pw,
            "The official We Y account. Speak freely, connect globally, build in public. #WeY",
            "San Francisco, CA",
            "https://wey.app",
            1,
            utc_now_iso(-60 * 24 * 120),
        ),
        (
            "alex_dev",
            "Alex Rivera",
            "alex@wey.app",
            demo_pw,
            "Full-stack builder & UI craftsperson. Shipping open-source tools and late-night espresso shots.",
            "Austin, TX",
            "https://alexrivera.dev",
            1,
            utc_now_iso(-60 * 24 * 90),
        ),
        (
            "maya_ai",
            "Maya Lin",
            "maya@wey.app",
            demo_pw,
            "ML Researcher exploring multimodal agents, tiny models & human-centered AI.",
            "Seattle, WA",
            "https://mayalin.ai",
            1,
            utc_now_iso(-60 * 24 * 75),
        ),
        (
            "kai_design",
            "Kai Nakamura",
            "kai@wey.app",
            demo_pw,
            "Product Designer. Obsessed with micro-interactions, typography & dark mode aesthetics.",
            "Tokyo / NYC",
            "https://kainakamura.design",
            0,
            utc_now_iso(-60 * 24 * 60),
        ),
        (
            "techpulse",
            "TechPulse Daily",
            "news@techpulse.io",
            demo_pw,
            "Breaking tech, startups, science & developer culture — curated every hour.",
            "Global",
            "https://techpulse.io",
            1,
            utc_now_iso(-60 * 24 * 45),
        ),
        (
            "cricket_hub",
            "Boundary Line",
            "sports@boundary.io",
            demo_pw,
            "Live match reactions, tactical breakdowns, and unforgettable sports moments.",
            "Mumbai / London",
            "",
            0,
            utc_now_iso(-60 * 24 * 30),
        ),
    ]

    user_ids = {}
    for u in users:
        cur = conn.execute(
            """
            INSERT INTO users (username, display_name, email, password_hash, bio, location, website, verified, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            u,
        )
        user_ids[u[0]] = cur.lastrowid

    # Follows (alex_dev is our default quick-demo user)
    follow_pairs = [
        ("alex_dev", "wey_official"),
        ("alex_dev", "maya_ai"),
        ("alex_dev", "kai_design"),
        ("alex_dev", "techpulse"),
        ("maya_ai", "alex_dev"),
        ("maya_ai", "wey_official"),
        ("maya_ai", "techpulse"),
        ("kai_design", "alex_dev"),
        ("kai_design", "wey_official"),
        ("techpulse", "maya_ai"),
        ("wey_official", "alex_dev"),
        ("cricket_hub", "alex_dev"),
    ]
    for f_from, f_to in follow_pairs:
        conn.execute(
            "INSERT INTO follows (follower_id, following_id, created_at) VALUES (?, ?, ?)",
            (user_ids[f_from], user_ids[f_to], utc_now_iso(-60 * 12)),
        )

    # Posts
    posts_seed = [
        (
            "wey_official",
            "Welcome to We Y! A fast, clean, real-time town square built for conversations that matter. Drop a #HelloWeY and introduce yourself!",
            None,
            None,
            "everyone",
            14820,
            -360,
        ),
        (
            "maya_ai",
            "Hot take: local-first apps + lightweight SQLite backends feel 10x snappier than over-engineered microservice stacks for 95% of products. #DevLife #Python",
            None,
            None,
            "everyone",
            6420,
            -290,
        ),
        (
            "kai_design",
            "Subtle typography hierarchy + high-contrast Lights Out dark mode makes long-form threads effortless to read at midnight. What theme do you use on #WeY?",
            None,
            None,
            "everyone",
            3910,
            -210,
        ),
        (
            "techpulse",
            "BREAKING: Open-source developer tooling adoption jumped 42% this year as teams prioritize speed, privacy, and zero-lock-in stacks. #TechNews #OpenSource",
            None,
            None,
            "everyone",
            11240,
            -155,
        ),
        (
            "alex_dev",
            "Just shipped the new real-time timeline, polls, DMs, and quote posts for #WeY! Try creating a poll or clicking any post to dive into a thread.",
            None,
            None,
            "everyone",
            2890,
            -95,
        ),
        (
            "cricket_hub",
            "What a finish under the lights! Last-ball six to seal the series — pure cinema. Drop your Player of the Match pick below! #Sports #MatchDay",
            None,
            None,
            "everyone",
            8310,
            -55,
        ),
    ]

    post_ids = []
    for author, content, reply_to, quote_of, policy, views, offset in posts_seed:
        cur = conn.execute(
            """
            INSERT INTO posts (user_id, content, reply_to_id, quote_of_id, reply_policy, views_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (user_ids[author], content, reply_to, quote_of, policy, views, utc_now_iso(offset)),
        )
        pid = cur.lastrowid
        post_ids.append(pid)
        index_hashtags(conn, pid, content)

    # Pin welcome post for wey_official and shipped post for alex_dev
    conn.execute("UPDATE users SET pinned_post_id = ? WHERE id = ?", (post_ids[0], user_ids["wey_official"]))
    conn.execute("UPDATE users SET pinned_post_id = ? WHERE id = ?", (post_ids[4], user_ids["alex_dev"]))

    # Poll on post #3 (kai_design theme poll)
    cur = conn.execute(
        "INSERT INTO polls (post_id, expires_at) VALUES (?, ?)",
        (post_ids[2], utc_now_iso(60 * 24 * 2)),
    )
    poll_id = cur.lastrowid
    opt_labels = ["Lights Out (Pure Black)", "Dim (Deep Slate)", "Light Mode"]
    opt_ids = []
    for idx, label in enumerate(opt_labels):
        oc = conn.execute(
            "INSERT INTO poll_options (poll_id, label, position) VALUES (?, ?, ?)",
            (poll_id, label, idx),
        )
        opt_ids.append(oc.lastrowid)

    conn.execute(
        "INSERT INTO poll_votes (poll_id, option_id, user_id, created_at) VALUES (?, ?, ?, ?)",
        (poll_id, opt_ids[0], user_ids["maya_ai"], utc_now_iso(-180)),
    )
    conn.execute(
        "INSERT INTO poll_votes (poll_id, option_id, user_id, created_at) VALUES (?, ?, ?, ?)",
        (poll_id, opt_ids[1], user_ids["techpulse"], utc_now_iso(-160)),
    )

    # Replies
    replies = [
        ("alex_dev", "100% agree @maya_ai — zero latency feels like magic when reading feeds!", post_ids[1], -250),
        ("kai_design", "Plus your database backup is literally a single file copy. #DevLife", post_ids[1], -230),
        ("maya_ai", "Congrats on the launch! The thread view and bookmarking are super crisp.", post_ids[4], -75),
    ]
    for author, content, reply_to, offset in replies:
        cur = conn.execute(
            "INSERT INTO posts (user_id, content, reply_to_id, views_count, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_ids[author], content, reply_to, 540, utc_now_iso(offset)),
        )
        index_hashtags(conn, cur.lastrowid, content)

    # Quote Post
    q_content = "Couldn't agree more with this. Simplicity scales surprisingly far! #WeY #Python"
    q_cur = conn.execute(
        "INSERT INTO posts (user_id, content, quote_of_id, views_count, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_ids["alex_dev"], q_content, post_ids[1], 1320, utc_now_iso(-40)),
    )
    index_hashtags(conn, q_cur.lastrowid, q_content)

    # Likes, Reposts, Bookmarks
    like_pairs = [
        ("alex_dev", post_ids[0]),
        ("alex_dev", post_ids[1]),
        ("maya_ai", post_ids[0]),
        ("maya_ai", post_ids[4]),
        ("kai_design", post_ids[0]),
        ("kai_design", post_ids[4]),
        ("techpulse", post_ids[0]),
        ("wey_official", post_ids[4]),
        ("cricket_hub", post_ids[0]),
    ]
    for u, pid in like_pairs:
        conn.execute(
            "INSERT OR IGNORE INTO likes (user_id, post_id, created_at) VALUES (?, ?, ?)",
            (user_ids[u], pid, utc_now_iso(-30)),
        )

    repost_pairs = [
        ("alex_dev", post_ids[3]),
        ("maya_ai", post_ids[4]),
        ("wey_official", post_ids[4]),
    ]
    for u, pid in repost_pairs:
        conn.execute(
            "INSERT OR IGNORE INTO reposts (user_id, post_id, created_at) VALUES (?, ?, ?)",
            (user_ids[u], pid, utc_now_iso(-25)),
        )

    conn.execute(
        "INSERT OR IGNORE INTO bookmarks (user_id, post_id, created_at) VALUES (?, ?, ?)",
        (user_ids["alex_dev"], post_ids[1], utc_now_iso(-20)),
    )

    # Notifications for alex_dev
    notifs = [
        ("alex_dev", "maya_ai", "like", post_ids[4], 0, -70),
        ("alex_dev", "maya_ai", "reply", post_ids[4], 0, -75),
        ("alex_dev", "wey_official", "repost", post_ids[4], 0, -50),
        ("alex_dev", "cricket_hub", "follow", None, 1, -120),
    ]
    for rec, act, ntype, pid, read, offset in notifs:
        conn.execute(
            """
            INSERT INTO notifications (recipient_id, actor_id, type, post_id, is_read, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_ids[rec], user_ids[act], ntype, pid, read, utc_now_iso(offset)),
        )

    # Direct Messages
    dms = [
        ("maya_ai", "alex_dev", "Hey Alex! Loved the new We Y interface — super responsive.", 1, -120),
        ("alex_dev", "maya_ai", "Thanks Maya! Let me know if you spot any edge cases in the polls or threads.", 1, -110),
        ("maya_ai", "alex_dev", "Will do! Just tested quote posts and everything worked smoothly.", 0, -15),
        ("kai_design", "alex_dev", "The dark mode contrast looks clean! Let's sync on icon spacing tomorrow.", 0, -30),
    ]
    for s, r, msg, read, offset in dms:
        conn.execute(
            "INSERT INTO messages (sender_id, recipient_id, content, is_read, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_ids[s], user_ids[r], msg, read, utc_now_iso(offset)),
        )

    conn.commit()
