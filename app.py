"""Blog Platform with Comments - Flask application (pages + RESTful JSON API)."""
import os
import re
import sqlite3
import uuid
from datetime import datetime
from functools import wraps

from flask import Flask, abort, g, jsonify, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import database as db
from config import Config

csrf = CSRFProtect()

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TRUE_VALUES = {"1", "true", "yes", "on"}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def json_error(message, status, errors=None):
    return jsonify({"error": message, "errors": errors or {}}), status


def get_payload():
    """Read JSON or form data (multipart/urlencoded) into a dict."""
    if request.is_json:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}
    return request.form.to_dict()


def to_int(value, default, minimum=1, maximum=None):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    number = max(number, minimum)
    if maximum is not None:
        number = min(number, maximum)
    return number


SQLITE_TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


def iso(value):
    """SQLite CURRENT_TIMESTAMP is UTC text; return it as ISO-8601 with a Z suffix."""
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    text = str(value).strip()
    if SQLITE_TIME_RE.match(text):
        return text.replace(" ", "T") + "Z"
    return text


def to_datetime(value):
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).strip().rstrip("Z"))
    except ValueError:
        return None


def escape_like(text):
    """Escape LIKE wildcards so user text is matched literally."""
    return text.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def wants_true(value):
    return value is True or str(value).strip().lower() in TRUE_VALUES


# --------------------------------------------------------------------------
# Image upload helpers
# --------------------------------------------------------------------------
def image_signature_ok(head, ext):
    if ext in ("jpg", "jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "gif":
        return head.startswith(b"GIF87a") or head.startswith(b"GIF89a")
    if ext == "webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return False


def validate_image(file_storage, allowed):
    """Return (extension, error_message). Checks extension AND file signature."""
    filename = secure_filename(file_storage.filename or "")
    if "." not in filename:
        return None, "Image must have a valid file name and extension."
    ext = filename.rsplit(".", 1)[1].lower()
    if ext not in allowed:
        return None, "Only " + ", ".join(sorted(allowed)) + " images are allowed."
    head = file_storage.stream.read(12)
    file_storage.stream.seek(0)
    if not image_signature_ok(head, ext):
        return None, "The uploaded file is not a valid image."
    return ext, None


def save_image(file_storage, ext, folder):
    os.makedirs(folder, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{ext}"
    file_storage.save(os.path.join(folder, name))
    return name


def delete_image(filename, folder):
    if not filename:
        return
    path = os.path.join(folder, os.path.basename(filename))
    try:
        os.remove(path)
    except OSError:
        pass


# --------------------------------------------------------------------------
# Data access helpers (all queries are parameterized)
# --------------------------------------------------------------------------
POST_SELECT = """
    SELECT p.id, p.user_id, p.title, p.content, p.category, p.image_filename,
           p.created_at, p.updated_at, u.username AS author,
           (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) AS comment_count
    FROM posts p
    JOIN users u ON u.id = p.user_id
"""


def post_to_dict(row):
    image_url = None
    if row["image_filename"]:
        image_url = url_for("static", filename="uploads/" + row["image_filename"])
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "author": row["author"],
        "title": row["title"],
        "content": row["content"],
        "category": row["category"],
        "image_url": image_url,
        "created_at": iso(row["created_at"]),
        "updated_at": iso(row["updated_at"]),
        "comment_count": int(row["comment_count"]),
    }


def fetch_post(post_id):
    row = db.query_one(POST_SELECT + " WHERE p.id = ?", (post_id,))
    return row


def fetch_posts(search="", category="", user_id=None, page=1, per_page=6):
    """Return (list_of_rows, total_count) using optional filters."""
    where, params = [], []
    if search:
        like = "%" + escape_like(search) + "%"
        where.append("(p.title LIKE ? ESCAPE '!' OR p.content LIKE ? ESCAPE '!' "
                     "OR u.username LIKE ? ESCAPE '!')")
        params += [like, like, like]
    if category:
        where.append("p.category = ?")
        params.append(category)
    if user_id is not None:
        where.append("p.user_id = ?")
        params.append(user_id)
    clause = (" WHERE " + " AND ".join(where)) if where else ""

    total = db.query_one(
        "SELECT COUNT(*) AS total FROM posts p JOIN users u ON u.id = p.user_id" + clause,
        tuple(params),
    )["total"]
    rows = db.query_all(
        POST_SELECT + clause + " ORDER BY p.created_at DESC, p.id DESC LIMIT ? OFFSET ?",
        tuple(params) + (per_page, (page - 1) * per_page),
    )
    return rows, int(total)


def comment_to_dict(row, current_user_id):
    return {
        "id": row["id"],
        "post_id": row["post_id"],
        "user_id": row["user_id"],
        "author": row["author"],
        "content": row["content"],
        "created_at": iso(row["created_at"]),
        "can_delete": current_user_id is not None and row["user_id"] == current_user_id,
    }


COMMENT_SELECT = """
    SELECT c.id, c.post_id, c.user_id, c.content, c.created_at, u.username AS author
    FROM comments c
    JOIN users u ON u.id = c.user_id
"""


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
def validate_post_data(data, categories):
    title = str(data.get("title", "")).strip()
    content = str(data.get("content", "")).strip()
    category = str(data.get("category", "")).strip()
    errors = {}
    if not 3 <= len(title) <= 200:
        errors["title"] = "Title must be 3 to 200 characters."
    if not 10 <= len(content) <= 20000:
        errors["content"] = "Content must be 10 to 20,000 characters."
    if category not in categories:
        errors["category"] = "Please choose a valid category."
    return {"title": title, "content": content, "category": category}, errors


def validate_registration(data):
    username = str(data.get("username", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    confirm = data.get("confirm_password")
    errors = {}
    if not USERNAME_RE.match(username):
        errors["username"] = "Username must be 3-30 characters: letters, numbers, underscore."
    if len(email) > 120 or not EMAIL_RE.match(email):
        errors["email"] = "Please enter a valid email address."
    if len(password) < 8 or len(password) > 128:
        errors["password"] = "Password must be 8 to 128 characters."
    elif not (re.search(r"[A-Za-z]", password) and re.search(r"\d", password)):
        errors["password"] = "Password must contain at least one letter and one number."
    if confirm is not None and str(confirm) != password:
        errors["confirm_password"] = "Passwords do not match."
    return {"username": username, "email": email, "password": password}, errors


# --------------------------------------------------------------------------
# Application factory
# --------------------------------------------------------------------------
def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is missing.")

    csrf.init_app(app)
    db.init_app(app)
    db.init_db(app.config["DATABASE_PATH"])  # creates tables on first run (safe to repeat)

    # ---------------- request lifecycle ----------------
    @app.before_request
    def load_current_user():
        g.user = None
        if request.endpoint == "static":
            return
        user_id = session.get("user_id")
        if user_id:
            g.user = db.query_one(
                "SELECT id, username, email, created_at FROM users WHERE id = ?", (user_id,)
            )
            if g.user is None:
                session.clear()

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.context_processor
    def inject_globals():
        return {"current_user": g.get("user"), "categories": app.config["CATEGORIES"]}

    @app.template_filter("pretty_date")
    def pretty_date(value):
        moment = to_datetime(value)
        return moment.strftime("%d %b %Y") if moment else ""

    @app.template_filter("iso_date")
    def iso_date(value):
        return iso(value) or ""

    # ---------------- auth helpers ----------------
    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.get("user") is None:
                if request.path.startswith("/api/"):
                    return json_error("Please log in to continue.", 401)
                return redirect(url_for("login_page"))
            return view(*args, **kwargs)
        return wrapped

    # ---------------- error handlers ----------------
    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        code = error.code or 500
        message = error.description or error.name
        if code == 413:
            message = "The uploaded file is too large. Maximum size is 2 MB."
        if request.path.startswith("/api/"):
            return json_error(message, code)
        if code == 404:
            return render_template("404.html"), 404
        return render_template("error.html", code=code, message=message), code

    @app.errorhandler(sqlite3.Error)
    def handle_db_error(error):
        app.logger.exception("Database error: %s", error)
        message = "A database error occurred. Please try again later."
        if request.path.startswith("/api/"):
            return json_error(message, 500)
        return render_template("error.html", code=500, message=message), 500

    # ======================================================================
    # PAGE ROUTES
    # ======================================================================
    @app.get("/")
    def index():
        search = request.args.get("q", "").strip()[:100]
        category = request.args.get("category", "").strip()
        if category not in app.config["CATEGORIES"]:
            category = ""
        page = to_int(request.args.get("page"), 1)
        per_page = app.config["POSTS_PER_PAGE"]
        rows, total = fetch_posts(search, category, None, page, per_page)
        pages = max(1, -(-total // per_page))
        return render_template(
            "index.html", posts=[post_to_dict(r) for r in rows], total=total,
            search=search, active_category=category, page=page, pages=pages,
        )

    @app.get("/register")
    def register_page():
        if g.user:
            return redirect(url_for("dashboard"))
        return render_template("register.html")

    @app.get("/login")
    def login_page():
        if g.user:
            return redirect(url_for("dashboard"))
        return render_template("login.html")

    @app.get("/dashboard")
    @login_required
    def dashboard():
        uid = g.user["id"]
        rows, _ = fetch_posts(user_id=uid, page=1, per_page=100)
        stats = db.query_one(
            """SELECT
                 (SELECT COUNT(*) FROM posts WHERE user_id = ?) AS posts,
                 (SELECT COUNT(*) FROM comments c JOIN posts p ON p.id = c.post_id
                    WHERE p.user_id = ?) AS comments_received,
                 (SELECT COUNT(*) FROM comments WHERE user_id = ?) AS comments_written""",
            (uid, uid, uid),
        )
        return render_template("dashboard.html", posts=[post_to_dict(r) for r in rows], stats=stats)

    @app.get("/post/create")
    @login_required
    def create_post_page():
        return render_template("create_post.html", post=None)

    @app.get("/post/<int:post_id>")
    def post_detail(post_id):
        row = fetch_post(post_id)
        if row is None:
            abort(404)
        return render_template("post_detail.html", post=post_to_dict(row))

    @app.get("/post/<int:post_id>/edit")
    @login_required
    def edit_post_page(post_id):
        row = fetch_post(post_id)
        if row is None:
            abort(404)
        if row["user_id"] != g.user["id"]:
            abort(403, description="You can only edit your own posts.")
        return render_template("edit_post.html", post=post_to_dict(row))

    # ======================================================================
    # REST API - AUTHENTICATION
    # ======================================================================
    @app.post("/api/register")
    def api_register():
        data = get_payload()
        clean, errors = validate_registration(data)
        if errors:
            return json_error("Please fix the highlighted fields.", 400, errors)

        existing = db.query_all(
            "SELECT username, email FROM users WHERE username = ? OR email = ?",
            (clean["username"], clean["email"]),
        )
        for row in existing:
            if row["username"].lower() == clean["username"].lower():
                errors["username"] = "This username is already taken."
            if row["email"].lower() == clean["email"]:
                errors["email"] = "An account with this email already exists."
        if errors:
            return json_error("Username or email already in use.", 409, errors)

        try:
            user_id = db.execute(
                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                (clean["username"], clean["email"], generate_password_hash(clean["password"])),
            )
        except sqlite3.IntegrityError:
            return json_error("Username or email already in use.", 409)

        session.clear()
        session["user_id"] = user_id
        session.permanent = True
        return jsonify({"message": "Account created successfully.",
                        "user": {"id": user_id, "username": clean["username"]}}), 201

    @app.post("/api/login")
    def api_login():
        data = get_payload()
        identifier = str(data.get("identifier") or data.get("username") or data.get("email") or "").strip()
        password = str(data.get("password", ""))
        if not identifier or not password:
            return json_error("Enter your username (or email) and password.", 400)

        user = db.query_one(
            "SELECT id, username, password_hash FROM users WHERE username = ? OR email = ?",
            (identifier, identifier.lower()),
        )
        if user is None or not check_password_hash(user["password_hash"], password):
            return json_error("Invalid username/email or password.", 401)

        session.clear()
        session["user_id"] = user["id"]
        session.permanent = True
        return jsonify({"message": "Logged in successfully.",
                        "user": {"id": user["id"], "username": user["username"]}}), 200

    @app.post("/api/logout")
    def api_logout():
        session.clear()
        return jsonify({"message": "Logged out successfully."}), 200

    # ======================================================================
    # REST API - POSTS
    # ======================================================================
    @app.get("/api/posts")
    def api_list_posts():
        search = request.args.get("search", "").strip()[:100]
        category = request.args.get("category", "").strip()
        page = to_int(request.args.get("page"), 1)
        per_page = to_int(request.args.get("per_page"), app.config["POSTS_PER_PAGE"], 1, 50)
        rows, total = fetch_posts(search, category, None, page, per_page)
        return jsonify({
            "posts": [post_to_dict(r) for r in rows],
            "page": page, "per_page": per_page, "total": total,
            "pages": max(1, -(-total // per_page)),
        }), 200

    @app.get("/api/posts/<int:post_id>")
    def api_get_post(post_id):
        row = fetch_post(post_id)
        if row is None:
            return json_error("Post not found.", 404)
        return jsonify({"post": post_to_dict(row)}), 200

    @app.post("/api/posts")
    @login_required
    def api_create_post():
        data = get_payload()
        clean, errors = validate_post_data(data, app.config["CATEGORIES"])
        image_ext, upload = None, request.files.get("image")
        if upload and upload.filename:
            image_ext, image_error = validate_image(upload, app.config["ALLOWED_IMAGE_EXTENSIONS"])
            if image_error:
                errors["image"] = image_error
        if errors:
            return json_error("Please fix the highlighted fields.", 400, errors)

        folder = app.config["UPLOAD_FOLDER"]
        filename = save_image(upload, image_ext, folder) if image_ext else None
        try:
            post_id = db.execute(
                "INSERT INTO posts (user_id, title, content, category, image_filename) "
                "VALUES (?, ?, ?, ?, ?)",
                (g.user["id"], clean["title"], clean["content"], clean["category"], filename),
            )
        except sqlite3.Error:
            delete_image(filename, folder)
            raise
        return jsonify({"message": "Post published.", "post": post_to_dict(fetch_post(post_id))}), 201

    @app.put("/api/posts/<int:post_id>")
    @login_required
    def api_update_post(post_id):
        row = fetch_post(post_id)
        if row is None:
            return json_error("Post not found.", 404)
        if row["user_id"] != g.user["id"]:
            return json_error("You can only edit your own posts.", 403)

        data = get_payload()
        clean, errors = validate_post_data(data, app.config["CATEGORIES"])
        image_ext, upload = None, request.files.get("image")
        if upload and upload.filename:
            image_ext, image_error = validate_image(upload, app.config["ALLOWED_IMAGE_EXTENSIONS"])
            if image_error:
                errors["image"] = image_error
        if errors:
            return json_error("Please fix the highlighted fields.", 400, errors)

        folder = app.config["UPLOAD_FOLDER"]
        old_image = row["image_filename"]
        new_image = old_image
        if image_ext:
            new_image = save_image(upload, image_ext, folder)
        elif wants_true(data.get("remove_image")):
            new_image = None

        try:
            db.execute(
                "UPDATE posts SET title = ?, content = ?, category = ?, image_filename = ?, "
                "updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND user_id = ?",
                (clean["title"], clean["content"], clean["category"], new_image,
                 post_id, g.user["id"]),
            )
        except sqlite3.Error:
            if new_image != old_image:
                delete_image(new_image, folder)
            raise
        if new_image != old_image:
            delete_image(old_image, folder)
        return jsonify({"message": "Post updated.", "post": post_to_dict(fetch_post(post_id))}), 200

    @app.delete("/api/posts/<int:post_id>")
    @login_required
    def api_delete_post(post_id):
        row = fetch_post(post_id)
        if row is None:
            return json_error("Post not found.", 404)
        if row["user_id"] != g.user["id"]:
            return json_error("You can only delete your own posts.", 403)
        db.execute("DELETE FROM posts WHERE id = ? AND user_id = ?", (post_id, g.user["id"]))
        delete_image(row["image_filename"], app.config["UPLOAD_FOLDER"])
        return jsonify({"message": "Post deleted."}), 200

    # ======================================================================
    # REST API - COMMENTS
    # ======================================================================
    @app.get("/api/posts/<int:post_id>/comments")
    def api_list_comments(post_id):
        if db.query_one("SELECT id FROM posts WHERE id = ?", (post_id,)) is None:
            return json_error("Post not found.", 404)
        rows = db.query_all(
            COMMENT_SELECT + " WHERE c.post_id = ? ORDER BY c.created_at ASC, c.id ASC", (post_id,)
        )
        uid = g.user["id"] if g.user else None
        return jsonify({"comments": [comment_to_dict(r, uid) for r in rows]}), 200

    @app.post("/api/posts/<int:post_id>/comments")
    @login_required
    def api_add_comment(post_id):
        if db.query_one("SELECT id FROM posts WHERE id = ?", (post_id,)) is None:
            return json_error("Post not found.", 404)
        content = str(get_payload().get("content", "")).strip()
        if not content:
            return json_error("Comment cannot be empty.", 400, {"content": "Comment cannot be empty."})
        if len(content) > 1000:
            return json_error("Comment is too long (maximum 1000 characters).", 400,
                              {"content": "Maximum 1000 characters."})
        comment_id = db.execute(
            "INSERT INTO comments (post_id, user_id, content) VALUES (?, ?, ?)",
            (post_id, g.user["id"], content),
        )
        row = db.query_one(COMMENT_SELECT + " WHERE c.id = ?", (comment_id,))
        return jsonify({"message": "Comment added.",
                        "comment": comment_to_dict(row, g.user["id"])}), 201

    @app.delete("/api/comments/<int:comment_id>")
    @login_required
    def api_delete_comment(comment_id):
        row = db.query_one("SELECT id, user_id FROM comments WHERE id = ?", (comment_id,))
        if row is None:
            return json_error("Comment not found.", 404)
        if row["user_id"] != g.user["id"]:
            return json_error("You can only delete your own comments.", 403)
        db.execute("DELETE FROM comments WHERE id = ? AND user_id = ?", (comment_id, g.user["id"]))
        return jsonify({"message": "Comment deleted."}), 200

    return app


app = create_app()

if __name__ == "__main__":
    from config import env_bool
    app.run(host="127.0.0.1", port=5000, debug=env_bool("FLASK_DEBUG", False))
