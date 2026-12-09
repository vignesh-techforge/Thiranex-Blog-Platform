/* Blog Platform - frontend logic. All data goes through the REST API using fetch(). */
(function () {
    "use strict";

    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var CSRF_TOKEN = csrfMeta ? csrfMeta.getAttribute("content") : "";

    // ------------------------------------------------------------------
    // API helper: sends the CSRF token and always returns {ok, status, data}
    // ------------------------------------------------------------------
    function api(url, options) {
        options = options || {};
        var headers = { "Accept": "application/json", "X-CSRFToken": CSRF_TOKEN };
        var init = { method: options.method || "GET", headers: headers, credentials: "same-origin" };

        if (options.json !== undefined) {
            headers["Content-Type"] = "application/json";
            init.body = JSON.stringify(options.json);
        } else if (options.formData) {
            init.body = options.formData; // browser sets multipart boundary
        }

        return fetch(url, init).then(function (response) {
            return response.json().catch(function () { return {}; }).then(function (data) {
                return { ok: response.ok, status: response.status, data: data };
            });
        }).catch(function () {
            return { ok: false, status: 0, data: { error: "Network error. Check your connection and try again." } };
        });
    }

    // ------------------------------------------------------------------
    // UI helpers
    // ------------------------------------------------------------------
    function showAlert(box, message, type) {
        if (!box) { return; }
        box.textContent = message;
        box.className = "alert alert-" + (type || "error");
        box.hidden = false;
    }

    function pageAlert(message, type) {
        var box = document.getElementById("page-alert");
        showAlert(box, message, type);
        if (box) { window.scrollTo({ top: 0, behavior: "smooth" }); }
    }

    function clearErrors(form) {
        form.querySelectorAll("[data-error-for]").forEach(function (el) { el.textContent = ""; });
        form.querySelectorAll(".field.invalid").forEach(function (el) { el.classList.remove("invalid"); });
        var alertBox = form.parentElement.querySelector("[data-form-alert]");
        if (alertBox) { alertBox.hidden = true; }
    }

    function showFieldErrors(form, errors) {
        Object.keys(errors || {}).forEach(function (name) {
            var holder = form.querySelector('[data-error-for="' + name + '"]');
            if (holder) {
                holder.textContent = errors[name];
                if (holder.parentElement) { holder.parentElement.classList.add("invalid"); }
            }
        });
    }

    function formAlert(form) {
        return form.parentElement.querySelector("[data-form-alert]");
    }

    function setBusy(button, busy, busyText) {
        if (!button) { return; }
        if (busy) {
            button.dataset.label = button.textContent;
            button.textContent = busyText || "Please wait...";
        } else if (button.dataset.label) {
            button.textContent = button.dataset.label;
        }
        button.disabled = busy;
    }

    function handleFailure(form, result) {
        showFieldErrors(form, result.data.errors);
        showAlert(formAlert(form), result.data.error || "Something went wrong. Please try again.", "error");
    }

    // ------------------------------------------------------------------
    // Navbar: mobile menu + logout
    // ------------------------------------------------------------------
    var navToggle = document.getElementById("nav-toggle");
    var navLinks = document.getElementById("nav-links");
    if (navToggle && navLinks) {
        navToggle.addEventListener("click", function () {
            var open = navLinks.classList.toggle("open");
            navToggle.setAttribute("aria-expanded", open ? "true" : "false");
        });
    }

    var logoutBtn = document.getElementById("logout-btn");
    if (logoutBtn) {
        logoutBtn.addEventListener("click", function () {
            api("/api/logout", { method: "POST" }).then(function () {
                window.location.href = "/";
            });
        });
    }

    // ------------------------------------------------------------------
    // Register
    // ------------------------------------------------------------------
    var registerForm = document.getElementById("register-form");
    if (registerForm) {
        registerForm.addEventListener("submit", function (event) {
            event.preventDefault();
            clearErrors(registerForm);
            var payload = {
                username: registerForm.username.value.trim(),
                email: registerForm.email.value.trim(),
                password: registerForm.password.value,
                confirm_password: registerForm.confirm_password.value
            };
            if (payload.password !== payload.confirm_password) {
                showFieldErrors(registerForm, { confirm_password: "Passwords do not match." });
                return;
            }
            var button = registerForm.querySelector("button[type=submit]");
            setBusy(button, true, "Creating account...");
            api("/api/register", { method: "POST", json: payload }).then(function (result) {
                if (result.ok) {
                    window.location.href = "/dashboard";
                } else {
                    setBusy(button, false);
                    handleFailure(registerForm, result);
                }
            });
        });
    }

    // ------------------------------------------------------------------
    // Login
    // ------------------------------------------------------------------
    var loginForm = document.getElementById("login-form");
    if (loginForm) {
        loginForm.addEventListener("submit", function (event) {
            event.preventDefault();
            clearErrors(loginForm);
            var payload = {
                identifier: loginForm.identifier.value.trim(),
                password: loginForm.password.value
            };
            var button = loginForm.querySelector("button[type=submit]");
            setBusy(button, true, "Logging in...");
            api("/api/login", { method: "POST", json: payload }).then(function (result) {
                if (result.ok) {
                    window.location.href = "/dashboard";
                } else {
                    setBusy(button, false);
                    handleFailure(loginForm, result);
                }
            });
        });
    }

    // ------------------------------------------------------------------
    // Create / edit post (multipart form -> REST API)
    // ------------------------------------------------------------------
    var postForm = document.getElementById("post-form");
    if (postForm) {
        var imageInput = document.getElementById("image");
        var preview = document.getElementById("image-preview");
        var MAX_BYTES = 2 * 1024 * 1024;

        if (imageInput) {
            imageInput.addEventListener("change", function () {
                var file = imageInput.files[0];
                var holder = postForm.querySelector('[data-error-for="image"]');
                holder.textContent = "";
                preview.hidden = true;
                if (!file) { return; }
                if (!/^image\//.test(file.type)) {
                    holder.textContent = "Please choose an image file.";
                    imageInput.value = "";
                    return;
                }
                if (file.size > MAX_BYTES) {
                    holder.textContent = "Image is larger than 2 MB.";
                    imageInput.value = "";
                    return;
                }
                preview.src = URL.createObjectURL(file);
                preview.hidden = false;
            });
        }

        postForm.addEventListener("submit", function (event) {
            event.preventDefault();
            clearErrors(postForm);
            var mode = postForm.dataset.mode;
            var postId = postForm.dataset.postId;
            var formData = new FormData(postForm);
            var url = mode === "edit" ? "/api/posts/" + postId : "/api/posts";
            var method = mode === "edit" ? "PUT" : "POST";
            var button = postForm.querySelector("button[type=submit]");
            setBusy(button, true, mode === "edit" ? "Saving..." : "Publishing...");

            api(url, { method: method, formData: formData }).then(function (result) {
                if (result.ok) {
                    window.location.href = "/post/" + result.data.post.id;
                } else {
                    setBusy(button, false);
                    handleFailure(postForm, result);
                }
            });
        });
    }

    // ------------------------------------------------------------------
    // Delete post (post page and dashboard)
    // ------------------------------------------------------------------
    document.querySelectorAll("[data-delete-post]").forEach(function (button) {
        button.addEventListener("click", function () {
            var postId = button.dataset.deletePost;
            if (!window.confirm("Delete this post and all its comments? This cannot be undone.")) { return; }
            button.disabled = true;
            api("/api/posts/" + postId, { method: "DELETE" }).then(function (result) {
                if (!result.ok) {
                    button.disabled = false;
                    pageAlert(result.data.error || "Could not delete the post.", "error");
                    return;
                }
                if (button.dataset.redirect) {
                    window.location.href = button.dataset.redirect;
                } else {
                    window.location.reload();
                }
            });
        });
    });

    // ------------------------------------------------------------------
    // Comments (load, add, delete)
    // ------------------------------------------------------------------
    var commentsSection = document.getElementById("comments");
    if (commentsSection) {
        var postIdForComments = commentsSection.dataset.postId;
        var listEl = document.getElementById("comment-list");
        var countEl = document.getElementById("comment-count");
        var commentForm = document.getElementById("comment-form");

        var formatDate = function (value) {
            var date = new Date(value);
            if (isNaN(date.getTime())) { return ""; }
            return date.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" }) +
                " " + date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
        };

        var renderComments = function (comments) {
            listEl.textContent = "";
            countEl.textContent = "(" + comments.length + ")";
            if (!comments.length) {
                var empty = document.createElement("li");
                empty.className = "muted";
                empty.textContent = "No comments yet. Be the first to comment.";
                listEl.appendChild(empty);
                return;
            }
            comments.forEach(function (comment) {
                var item = document.createElement("li");
                item.className = "comment";

                var head = document.createElement("div");
                head.className = "comment-head";
                var who = document.createElement("span");
                var name = document.createElement("strong");
                name.textContent = comment.author;
                var when = document.createElement("span");
                when.className = "muted";
                when.textContent = "  " + formatDate(comment.created_at);
                who.appendChild(name);
                who.appendChild(when);
                head.appendChild(who);

                if (comment.can_delete) {
                    var del = document.createElement("button");
                    del.type = "button";
                    del.className = "btn btn-danger btn-sm";
                    del.textContent = "Delete";
                    del.addEventListener("click", function () { deleteComment(comment.id, del); });
                    head.appendChild(del);
                }

                var body = document.createElement("p");
                body.className = "comment-body";
                body.textContent = comment.content; // textContent keeps user text safe from XSS

                item.appendChild(head);
                item.appendChild(body);
                listEl.appendChild(item);
            });
        };

        var loadComments = function () {
            api("/api/posts/" + postIdForComments + "/comments").then(function (result) {
                if (result.ok) {
                    renderComments(result.data.comments);
                } else {
                    listEl.textContent = "";
                    var failed = document.createElement("li");
                    failed.className = "muted";
                    failed.textContent = result.data.error || "Could not load comments.";
                    listEl.appendChild(failed);
                }
            });
        };

        var deleteComment = function (commentId, button) {
            if (!window.confirm("Delete this comment?")) { return; }
            button.disabled = true;
            api("/api/comments/" + commentId, { method: "DELETE" }).then(function (result) {
                if (result.ok) {
                    loadComments();
                } else {
                    button.disabled = false;
                    pageAlert(result.data.error || "Could not delete the comment.", "error");
                }
            });
        };

        if (commentForm) {
            commentForm.addEventListener("submit", function (event) {
                event.preventDefault();
                var holder = commentForm.querySelector('[data-error-for="content"]');
                holder.textContent = "";
                var content = commentForm.content.value.trim();
                if (!content) {
                    holder.textContent = "Comment cannot be empty.";
                    return;
                }
                var button = commentForm.querySelector("button[type=submit]");
                setBusy(button, true, "Posting...");
                api("/api/posts/" + postIdForComments + "/comments", {
                    method: "POST", json: { content: content }
                }).then(function (result) {
                    setBusy(button, false);
                    if (result.ok) {
                        commentForm.content.value = "";
                        loadComments();
                    } else {
                        holder.textContent = result.data.error || "Could not post the comment.";
                    }
                });
            });
        }

        loadComments();
    }
})();
