import os
import tempfile
import unittest

import db
import app as wey_app


class WeYApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
        self.tmp.close()
        db.DB_PATH = self.tmp.name
        db.init_db()
        wey_app.app.config["TESTING"] = True
        self.client = wey_app.app.test_client()

    def tearDown(self):
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass

    def test_index_and_svg_assets(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"We Y", res.data)

        av = self.client.get("/api/avatar/alex_dev")
        self.assertEqual(av.status_code, 200)
        self.assertIn(b"<svg", av.data)

        bn = self.client.get("/api/banner/alex_dev")
        self.assertEqual(bn.status_code, 200)
        self.assertIn(b"<svg", bn.data)

    def test_register_login_and_feed(self):
        res = self.client.post(
            "/api/auth/register",
            json={
                "username": "sam_tester",
                "display_name": "Sam Tester",
                "email": "sam@test.dev",
                "password": "password123",
            },
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["user"]["username"], "sam_tester")

        feed = self.client.get("/api/feed?tab=for_you")
        self.assertEqual(feed.status_code, 200)
        posts = feed.get_json()["posts"]
        self.assertGreaterEqual(len(posts), 5)

    def test_post_poll_interactions_and_dm(self):
        # Demo login as alex_dev
        res = self.client.post("/api/auth/demo", json={"username": "alex_dev"})
        self.assertEqual(res.status_code, 200)

        # Create post with poll and hashtag
        post_res = self.client.post(
            "/api/posts",
            json={
                "content": "Testing #WeY polls! @maya_ai",
                "poll_options": ["Option A", "Option B"],
                "poll_hours": 24,
            },
        )
        self.assertEqual(post_res.status_code, 201)
        post = post_res.get_json()["post"]
        self.assertIsNotNone(post["poll"])
        poll_id = post["poll"]["id"]
        opt_id = post["poll"]["options"][0]["id"]

        # Vote on poll
        vote_res = self.client.post(f"/api/polls/{poll_id}/vote", json={"option_id": opt_id})
        self.assertEqual(vote_res.status_code, 200)
        self.assertEqual(vote_res.get_json()["poll"]["total_votes"], 1)

        # Like, repost, bookmark
        like_res = self.client.post(f"/api/posts/{post['id']}/like")
        self.assertTrue(like_res.get_json()["liked"])

        rp_res = self.client.post(f"/api/posts/{post['id']}/repost")
        self.assertTrue(rp_res.get_json()["reposted"])

        bm_res = self.client.post(f"/api/posts/{post['id']}/bookmark")
        self.assertTrue(bm_res.get_json()["bookmarked"])

        # Reply
        reply_res = self.client.post(
            "/api/posts",
            json={"content": "Replying to thread!", "reply_to_id": post["id"]},
        )
        self.assertEqual(reply_res.status_code, 201)

        detail = self.client.get(f"/api/posts/{post['id']}").get_json()
        self.assertEqual(len(detail["replies"]), 1)

        # Search hashtag
        sr = self.client.get("/api/search?q=%23WeY").get_json()
        self.assertGreaterEqual(len(sr["posts"]), 1)

        # Direct Message
        dm_res = self.client.post("/api/messages/maya_ai", json={"content": "Ping from test"})
        self.assertEqual(dm_res.status_code, 201)
        thread = self.client.get("/api/messages/maya_ai").get_json()
        self.assertTrue(any(m["content"] == "Ping from test" for m in thread["messages"]))


if __name__ == "__main__":
    unittest.main()
