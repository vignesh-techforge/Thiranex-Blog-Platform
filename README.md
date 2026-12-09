# Blog Platform with Comments (SQLite edition)

Thiranex Internship - Task 4 (Full Stack Development)

A Flask + SQLite blogging site. Users register, log in, write posts (with an optional image),
search and filter posts, and discuss them in comments. The pages talk to a RESTful JSON API
through JavaScript `fetch()`. **No database server is needed**: SQLite is built into Python.

## Features

- Registration, login, logout, Werkzeug password hashing, session authentication
- Create / edit / delete posts (title, content, category, optional image)
- Only the owner can edit or delete a post; only the author can delete a comment
- Home page with post cards, search, category filter and pagination
- Post detail page with comments (loaded through the API), author and date
- User dashboard with statistics and the user's posts
- Responsive layout (desktop, tablet, mobile)
- Security: parameterized SQL, CSRF protection, server-side validation, upload validation
  (extension, size and file signature), safe error pages

## Run it (Windows Command Prompt)

```cmd
cd Thiranex_Blog_Platform_SQLite
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 in your browser.

The database file `blog_platform.db` and its tables are created automatically on the first run.
You can also create it yourself with `python init_db.py`.

A `.env` file is **optional**. To change settings, copy `.env.example` to `.env` and edit it.

## Run the tests

```cmd
python -m unittest discover -s tests -v
```

Each test uses its own temporary database file, so your real `blog_platform.db` is never touched.

## Reset the database

Stop the server, delete `blog_platform.db`, then run `python app.py` again.

## REST API

| Method | Endpoint | Purpose | Login needed |
|---|---|---|---|
| POST | /api/register | Create account | No |
| POST | /api/login | Log in | No |
| POST | /api/logout | Log out | No |
| GET | /api/posts?search=&category=&page= | List posts | No |
| GET | /api/posts/<id> | One post | No |
| POST | /api/posts | Create post | Yes |
| PUT | /api/posts/<id> | Edit own post | Yes (owner) |
| DELETE | /api/posts/<id> | Delete own post | Yes (owner) |
| GET | /api/posts/<id>/comments | List comments | No |
| POST | /api/posts/<id>/comments | Add comment | Yes |
| DELETE | /api/comments/<id> | Delete own comment | Yes (author) |

Status codes: 200 OK, 201 Created, 400 validation error, 401 not logged in, 403 not the owner,
404 not found, 409 duplicate username/email, 413 file too large.

## Project structure

```
app.py            Flask app: page routes + REST API
config.py         Settings (SQLite file path, upload rules, categories)
database.py       SQLite helpers (parameterized queries)
init_db.py        Creates the database file and tables
schema.sql        Complete SQLite schema (users, posts, comments)
templates/        HTML pages
static/css/       style.css
static/js/        main.js (fetch API integration)
static/uploads/   Uploaded images
tests/            Automated tests
```

## Upload to GitHub

```cmd
git init
git add .
git commit -m "Thiranex Task 4: Blog Platform with Comments (SQLite)"
git branch -M main
git remote add origin https://github.com/<your-username>/thiranex-blog-platform.git
git push -u origin main
```

`.gitignore` keeps the database, `.secret_key`, `.env` and uploaded images out of GitHub.
