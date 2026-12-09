"""Automated tests for the Blog Platform.

Run from the project folder (virtual environment active):

    python -m unittest discover -s tests -v

Every test gets its own temporary SQLite database file, so your real
blog_platform.db is never touched.
"""
import io
import os
import re
import shutil
import tempfile
import unittest

# Importing app.py builds a default app object; keep its database out of the project folder.
_IMPORT_DIR = tempfile.mkdtemp()
os.environ["DATABASE_PATH"] = os.path.join(_IMPORT_DIR, "import_only.db")

import database  # noqa: E402
from app import create_app  # noqa: E402
from config import TestConfig  # noqa: E402
from werkzeug.security import check_password_hash  # noqa: E402

# A tiny valid 1x1 PNG image
PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\x9f\x8e"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def tearDownModule():
    shutil.rmtree(_IMPORT_DIR, ignore_errors=True)


class BaseTestCase(unittest.TestCase):
    config_overrides = {}

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.upload_dir = os.path.join(self.temp_dir, "uploads")
        os.makedirs(self.upload_dir)
        overrides = {
            "UPLOAD_FOLDER": self.upload_dir,
            "DATABASE_PATH": os.path.join(self.temp_dir, "test.db"),  # fresh database per test
        }
        overrides.update(self.config_overrides)
        self.app = create_app(type("TestCfg", (TestConfig,), overrides))
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # ---------- helpers ----------
    def register(self, client=None, username="alice", email="alice@example.com", password="Passw0rd123"):
        client = client or self.client
        return client.post("/api/register", json={
            "username": username, "email": email,
            "password": password, "confirm_password": password})

    def login(self, client=None, identifier="alice", password="Passw0rd123"):
        client = client or self.client
        return client.post("/api/login", json={"identifier": identifier, "password": password})

    def new_client(self, username, email):
        client = self.app.test_client()
        self.register(client, username, email)
        return client

    def post_data(self, **overrides):
        data = {"title": "My first post", "content": "This is the body of my first blog post.",
                "category": "Technology"}
        data.update(overrides)
        return data

    def create_post(self, client=None, **overrides):
        client = client or self.client
        return client.post("/api/posts", data=self.post_data(**overrides),
                           content_type="multipart/form-data")

    def db_query(self, sql, params=()):
        with self.app.app_context():
            return database.query_all(sql, params)


# ======================================================================
class RegistrationTests(BaseTestCase):
    def test_register_success_logs_user_in(self):
        response = self.register()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["user"]["username"], "alice")
        self.assertEqual(self.client.get("/dashboard").status_code, 200)

    def test_password_is_hashed_not_plain_text(self):
        self.register()
        row = self.db_query("SELECT password_hash FROM users WHERE username = ?", ("alice",))[0]
        self.assertNotEqual(row["password_hash"], "Passw0rd123")
        self.assertTrue(check_password_hash(row["password_hash"], "Passw0rd123"))

    def test_duplicate_username_rejected(self):
        self.register()
        response = self.register(self.app.test_client(), email="other@example.com")
        self.assertEqual(response.status_code, 409)
        self.assertIn("username", response.get_json()["errors"])

    def test_duplicate_email_rejected(self):
        self.register()
        response = self.register(self.app.test_client(), username="bob")
        self.assertEqual(response.status_code, 409)
        self.assertIn("email", response.get_json()["errors"])

    def test_invalid_registration_input(self):
        response = self.client.post("/api/register", json={
            "username": "a!", "email": "not-an-email", "password": "short", "confirm_password": "x"})
        self.assertEqual(response.status_code, 400)
        errors = response.get_json()["errors"]
        for field in ("username", "email", "password", "confirm_password"):
            self.assertIn(field, errors)

    def test_password_needs_letter_and_number(self):
        response = self.client.post("/api/register", json={
            "username": "carol", "email": "c@example.com", "password": "onlyletters"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.get_json()["errors"])


class LoginLogoutTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.client.post("/api/logout")

    def test_login_with_username(self):
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/dashboard").status_code, 200)

    def test_login_with_email(self):
        self.assertEqual(self.login(identifier="alice@example.com").status_code, 200)

    def test_wrong_password_rejected(self):
        self.assertEqual(self.login(password="WrongPass1").status_code, 401)

    def test_unknown_user_rejected(self):
        self.assertEqual(self.login(identifier="nobody").status_code, 401)

    def test_empty_login_is_bad_request(self):
        response = self.client.post("/api/login", json={})
        self.assertEqual(response.status_code, 400)

    def test_sql_injection_attempt_fails(self):
        response = self.client.post("/api/login", json={"identifier": "' OR '1'='1", "password": "x' OR '1'='1"})
        self.assertEqual(response.status_code, 401)

    def test_logout_ends_session(self):
        self.login()
        response = self.client.post("/api/logout")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/dashboard").status_code, 302)


class PostTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.register()

    def test_create_post(self):
        response = self.create_post()
        self.assertEqual(response.status_code, 201)
        post = response.get_json()["post"]
        self.assertEqual(post["title"], "My first post")
        self.assertEqual(post["author"], "alice")
        self.assertEqual(len(self.db_query("SELECT id FROM posts")), 1)

    def test_create_post_requires_login(self):
        response = self.create_post(client=self.app.test_client())
        self.assertEqual(response.status_code, 401)

    def test_create_post_validation(self):
        response = self.create_post(title="ab", content="short", category="Nope")
        self.assertEqual(response.status_code, 400)
        for field in ("title", "content", "category"):
            self.assertIn(field, response.get_json()["errors"])

    def test_list_and_get_post(self):
        post_id = self.create_post().get_json()["post"]["id"]
        listing = self.client.get("/api/posts")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.get_json()["total"], 1)
        single = self.client.get(f"/api/posts/{post_id}")
        self.assertEqual(single.status_code, 200)
        self.assertEqual(single.get_json()["post"]["id"], post_id)

    def test_get_missing_post_is_404_json(self):
        response = self.client.get("/api/posts/9999")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.get_json())

    def test_search_and_category_filter(self):
        self.create_post(title="Learning Flask", category="Programming")
        self.create_post(title="Trip to Goa", content="Beaches, food and sunsets in Goa.", category="Travel")
        self.assertEqual(self.client.get("/api/posts?search=flask").get_json()["total"], 1)
        self.assertEqual(self.client.get("/api/posts?category=Travel").get_json()["total"], 1)
        self.assertEqual(self.client.get("/api/posts?search=goa&category=Programming").get_json()["total"], 0)
        self.assertEqual(self.client.get("/api/posts?search=' OR 1=1 --").get_json()["total"], 0)

    def test_search_wildcards_are_literal(self):
        self.create_post(title="Plain title")
        self.assertEqual(self.client.get("/api/posts?search=%25").get_json()["total"], 0)

    def test_owner_can_edit_post(self):
        post_id = self.create_post().get_json()["post"]["id"]
        response = self.client.put(f"/api/posts/{post_id}", data=self.post_data(title="Updated title"),
                                   content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["post"]["title"], "Updated title")

    def test_edit_with_json_body(self):
        post_id = self.create_post().get_json()["post"]["id"]
        response = self.client.put(f"/api/posts/{post_id}", json=self.post_data(category="Health"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["post"]["category"], "Health")

    def test_other_user_cannot_edit_or_delete_post(self):
        post_id = self.create_post().get_json()["post"]["id"]
        mallory = self.new_client("mallory", "mallory@example.com")
        edit = mallory.put(f"/api/posts/{post_id}", json=self.post_data(title="Hacked title"))
        delete = mallory.delete(f"/api/posts/{post_id}")
        self.assertEqual(edit.status_code, 403)
        self.assertEqual(delete.status_code, 403)
        self.assertEqual(self.client.get(f"/api/posts/{post_id}").get_json()["post"]["title"], "My first post")

    def test_anonymous_cannot_edit_or_delete_post(self):
        post_id = self.create_post().get_json()["post"]["id"]
        anon = self.app.test_client()
        self.assertEqual(anon.put(f"/api/posts/{post_id}", json=self.post_data()).status_code, 401)
        self.assertEqual(anon.delete(f"/api/posts/{post_id}").status_code, 401)

    def test_owner_can_delete_post(self):
        post_id = self.create_post().get_json()["post"]["id"]
        response = self.client.delete(f"/api/posts/{post_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(f"/api/posts/{post_id}").status_code, 404)

    def test_edit_or_delete_missing_post_is_404(self):
        self.assertEqual(self.client.put("/api/posts/9999", json=self.post_data()).status_code, 404)
        self.assertEqual(self.client.delete("/api/posts/9999").status_code, 404)

    def test_image_upload_valid_png(self):
        response = self.client.post("/api/posts", content_type="multipart/form-data", data={
            **self.post_data(), "image": (io.BytesIO(PNG_BYTES), "cover.png")})
        self.assertEqual(response.status_code, 201)
        image_url = response.get_json()["post"]["image_url"]
        self.assertTrue(image_url.endswith(".png"))
        self.assertEqual(len(os.listdir(self.upload_dir)), 1)

    def test_image_upload_rejects_wrong_extension(self):
        response = self.client.post("/api/posts", content_type="multipart/form-data", data={
            **self.post_data(), "image": (io.BytesIO(b"print('hi')"), "script.py")})
        self.assertEqual(response.status_code, 400)
        self.assertIn("image", response.get_json()["errors"])
        self.assertEqual(os.listdir(self.upload_dir), [])

    def test_image_upload_rejects_fake_image_content(self):
        response = self.client.post("/api/posts", content_type="multipart/form-data", data={
            **self.post_data(), "image": (io.BytesIO(b"this is not really a png"), "fake.png")})
        self.assertEqual(response.status_code, 400)
        self.assertIn("image", response.get_json()["errors"])

    def test_image_too_large_is_rejected(self):
        big = PNG_BYTES + b"0" * (3 * 1024 * 1024)
        response = self.client.post("/api/posts", content_type="multipart/form-data", data={
            **self.post_data(), "image": (io.BytesIO(big), "big.png")})
        self.assertEqual(response.status_code, 413)

    def test_remove_image_on_edit_and_delete_cleans_file(self):
        created = self.client.post("/api/posts", content_type="multipart/form-data", data={
            **self.post_data(), "image": (io.BytesIO(PNG_BYTES), "cover.png")}).get_json()["post"]
        self.assertEqual(len(os.listdir(self.upload_dir)), 1)
        response = self.client.put(f"/api/posts/{created['id']}", content_type="multipart/form-data",
                                   data={**self.post_data(), "remove_image": "true"})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()["post"]["image_url"])
        self.assertEqual(os.listdir(self.upload_dir), [])


class CommentTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.post_id = self.create_post().get_json()["post"]["id"]
        self.url = f"/api/posts/{self.post_id}/comments"

    def test_add_comment(self):
        response = self.client.post(self.url, json={"content": "Nice article!"})
        self.assertEqual(response.status_code, 201)
        comment = response.get_json()["comment"]
        self.assertEqual(comment["author"], "alice")
        self.assertTrue(comment["can_delete"])

    def test_comments_are_listed_publicly(self):
        self.client.post(self.url, json={"content": "First!"})
        response = self.app.test_client().get(self.url)
        self.assertEqual(response.status_code, 200)
        comments = response.get_json()["comments"]
        self.assertEqual(len(comments), 1)
        self.assertFalse(comments[0]["can_delete"])

    def test_comment_requires_login(self):
        response = self.app.test_client().post(self.url, json={"content": "Anonymous"})
        self.assertEqual(response.status_code, 401)

    def test_comment_validation(self):
        self.assertEqual(self.client.post(self.url, json={"content": "   "}).status_code, 400)
        self.assertEqual(self.client.post(self.url, json={"content": "x" * 1001}).status_code, 400)

    def test_comment_on_missing_post(self):
        self.assertEqual(self.client.post("/api/posts/9999/comments", json={"content": "Hi"}).status_code, 404)
        self.assertEqual(self.client.get("/api/posts/9999/comments").status_code, 404)

    def test_owner_can_delete_own_comment(self):
        comment_id = self.client.post(self.url, json={"content": "Delete me"}).get_json()["comment"]["id"]
        response = self.client.delete(f"/api/comments/{comment_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(self.url).get_json()["comments"], [])

    def test_other_user_cannot_delete_comment(self):
        comment_id = self.client.post(self.url, json={"content": "Mine"}).get_json()["comment"]["id"]
        mallory = self.new_client("mallory", "mallory@example.com")
        self.assertEqual(mallory.delete(f"/api/comments/{comment_id}").status_code, 403)
        self.assertEqual(len(self.client.get(self.url).get_json()["comments"]), 1)

    def test_anonymous_cannot_delete_comment(self):
        comment_id = self.client.post(self.url, json={"content": "Mine"}).get_json()["comment"]["id"]
        self.assertEqual(self.app.test_client().delete(f"/api/comments/{comment_id}").status_code, 401)

    def test_delete_missing_comment(self):
        self.assertEqual(self.client.delete("/api/comments/9999").status_code, 404)

    def test_deleting_post_removes_its_comments(self):
        self.client.post(self.url, json={"content": "Bye"})
        self.client.delete(f"/api/posts/{self.post_id}")
        self.assertEqual(self.db_query("SELECT id FROM comments"), [])


class PageTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.post_id = self.create_post(title="Hello Readers").get_json()["post"]["id"]

    def test_home_page_lists_posts_from_database(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Hello Readers", response.data)

    def test_home_search_and_category(self):
        self.assertIn(b"Hello Readers", self.client.get("/?q=readers").data)
        self.assertNotIn(b"Hello Readers", self.client.get("/?q=zzzzzz").data)
        self.assertNotIn(b"Hello Readers", self.client.get("/?category=Travel").data)

    def test_post_detail_page(self):
        response = self.client.get(f"/post/{self.post_id}")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Hello Readers", response.data)

    def test_unknown_page_shows_custom_404(self):
        response = self.client.get("/post/9999")
        self.assertEqual(response.status_code, 404)
        self.assertIn(b"Page not found", response.data)

    def test_dashboard_requires_login(self):
        response = self.app.test_client().get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_dashboard_shows_user_posts(self):
        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Hello Readers", response.data)

    def test_create_and_edit_pages_require_login(self):
        anon = self.app.test_client()
        self.assertEqual(anon.get("/post/create").status_code, 302)
        self.assertEqual(anon.get(f"/post/{self.post_id}/edit").status_code, 302)

    def test_edit_page_forbidden_for_other_user(self):
        mallory = self.new_client("mallory", "mallory@example.com")
        self.assertEqual(mallory.get(f"/post/{self.post_id}/edit").status_code, 403)
        self.assertEqual(self.client.get(f"/post/{self.post_id}/edit").status_code, 200)

    def test_html_in_posts_is_escaped(self):
        self.create_post(title="<script>alert(1)</script>")
        html = self.client.get("/").data
        self.assertNotIn(b"<script>alert(1)</script>", html)
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_security_headers_present(self):
        response = self.client.get("/")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")


class SqliteTests(BaseTestCase):
    def test_tables_are_created_automatically(self):
        tables = database.list_tables(self.app.config["DATABASE_PATH"])
        self.assertEqual(tables, ["comments", "posts", "users"])

    def test_api_dates_are_utc_iso_strings(self):
        self.register()
        post = self.create_post().get_json()["post"]
        self.assertRegex(post["created_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_username_and_email_are_case_insensitive_unique(self):
        self.register()
        response = self.register(self.app.test_client(), username="ALICE", email="ALICE@example.com")
        self.assertEqual(response.status_code, 409)

    def test_foreign_keys_are_enforced(self):
        import sqlite3
        with self.app.app_context():
            with self.assertRaises(sqlite3.IntegrityError):
                database.execute(
                    "INSERT INTO posts (user_id, title, content, category) VALUES (?, ?, ?, ?)",
                    (999, "Orphan", "No such user", "Other"))


class CsrfTests(BaseTestCase):
    config_overrides = {"WTF_CSRF_ENABLED": True}

    def test_post_without_csrf_token_is_rejected(self):
        response = self.client.post("/api/login", json={"identifier": "alice", "password": "x"})
        self.assertEqual(response.status_code, 400)

    def test_post_with_csrf_token_is_accepted(self):
        page = self.client.get("/login").get_data(as_text=True)
        token = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
        response = self.client.post("/api/login", json={"identifier": "alice", "password": "x"},
                                    headers={"X-CSRFToken": token})
        self.assertEqual(response.status_code, 401)  # passed CSRF, failed credentials


if __name__ == "__main__":
    unittest.main()
