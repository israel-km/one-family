"""Entry point for online hosting (gunicorn wsgi:app). Loads demo data if needed."""
from pathlib import Path

from werkzeug.middleware.proxy_fix import ProxyFix

from app import create_app
from manage import init_database

app = create_app()
database = Path(app.config["DATABASE"])
if not database.exists():
    init_database(str(database))
# The host's proxy terminates HTTPS and passes on the visitor's address.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
