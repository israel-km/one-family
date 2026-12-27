"""Passwords, sessions, CSRF protection, role checks and HTTP headers."""
import hashlib
import hmac
import secrets
import time
from functools import wraps

from flask import abort, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db

# scrypt where the Python build supports it, otherwise PBKDF2.
HASH_METHOD = "scrypt" if hasattr(hashlib, "scrypt") else "pbkdf2:sha256:600000"
MAX_ATTEMPTS = 5
LOCK_SECONDS = 15 * 60


def hash_password(password):
    return generate_password_hash(password, method=HASH_METHOD)


_DUMMY_HASH = hash_password(secrets.token_hex(16))


def verify_login(username, password, ip):
    """Return (user, error). The error never says whether the username exists."""
    conn = get_db()
    key = username.lower()
    since = int(time.time()) - LOCK_SECONDS
    conn.execute("DELETE FROM login_attempts WHERE at < ?", (since,))
    failures = conn.execute(
        "SELECT COUNT(*) FROM login_attempts WHERE username = ? AND ip = ?", (key, ip)
    ).fetchone()[0]
    if failures >= MAX_ATTEMPTS:
        return None, "Too many failed attempts. Please wait 15 minutes and try again."
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    # Always do one hash check so response time does not reveal valid usernames.
    ok = check_password_hash(user["password_hash"] if user else _DUMMY_HASH, password)
    if not (user and ok and user["is_active"]):
        conn.execute("INSERT INTO login_attempts VALUES (?, ?, ?)", (key, ip, int(time.time())))
        return None, "The username or password is not correct."
    conn.execute("DELETE FROM login_attempts WHERE username = ? AND ip = ?", (key, ip))
    return user, None


def start_session(user):
    session.clear()
    session.permanent = True
    session["uid"] = user["id"]
    session["ver"] = user["session_version"]


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def login_required(role=None):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login"))
            if g.user["must_change_password"] and request.endpoint != "auth.password":
                return redirect(url_for("auth.password"))
            if role and g.user["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def init_app(app):
    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        if request.endpoint == "static":
            return
        if "uid" in session:
            user = get_db().execute(
                "SELECT * FROM users WHERE id = ?", (session["uid"],)
            ).fetchone()
            # Deactivation or a password change ends existing sessions.
            if user and user["is_active"] and user["session_version"] == session.get("ver"):
                g.user = user
            else:
                session.clear()
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            if not sent or not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()):
                abort(400)

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response
