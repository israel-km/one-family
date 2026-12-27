import os
from pathlib import Path

from app import create_app

app = create_app()

if __name__ == "__main__":
    if not Path(app.config["DATABASE"]).exists():
        raise SystemExit("No database yet. Run: python manage.py init")
    # Debug stays off: Flask's debugger would let visitors run code.
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")),
            debug=False)
