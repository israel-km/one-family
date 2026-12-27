"""One Family: a demo family savings website. No real money is moved."""
import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, render_template

from . import db, security, services

BASE_DIR = Path(__file__).resolve().parent.parent


def load_env_file(path=BASE_DIR / ".env"):
    """Read simple KEY=VALUE lines; real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def _secret_key(instance_path):
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    key_file = Path(instance_path) / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
        key_file.chmod(0o600)
    return key_file.read_text().strip()


def create_app(config=None):
    load_env_file()
    app = Flask(__name__, instance_path=str(BASE_DIR / "instance"))
    Path(app.instance_path).mkdir(exist_ok=True)
    app.config.update(
        DATABASE=str(Path(app.instance_path) / "one_family.db"),
        DEMO_MODE=os.environ.get("DEMO_MODE", "1") == "1",
        # A shared online demo: the published demo accounts must keep working.
        PUBLIC_DEMO=os.environ.get("PUBLIC_DEMO", "0") == "1",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    app.config.update(config or {})
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _secret_key(app.instance_path)

    app.teardown_appcontext(db.close_db)
    security.init_app(app)

    from .routes import admin, auth, member
    app.register_blueprint(auth.bp)
    app.register_blueprint(member.bp)
    app.register_blueprint(admin.bp)

    app.jinja_env.filters["ugx"] = services.format_ugx
    app.jinja_env.filters["nicedate"] = services.nice_date
    app.jinja_env.filters["localtime"] = services.local_time

    messages = {
        400: "That request could not be accepted. Go back, refresh the page and try again.",
        403: "Your account does not have access to this page.",
        404: "We could not find that page or record.",
        413: "That request was too large.",
    }
    for code, message in messages.items():
        app.register_error_handler(
            code,
            lambda e, c=code, m=message: (render_template("error.html", code=c, message=m), c),
        )
    return app
