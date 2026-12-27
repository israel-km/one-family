"""Rebuilds the app's folders (in site/) from files uploaded loose to GitHub."""
import shutil
from pathlib import Path

LAYOUT = {
    "": "manage.py wsgi.py requirements.txt",
    "app": "db.py schema.sql security.py services.py",
    "app/routes": "admin.py auth.py member.py",
    "app/templates": "base.html contribute.html error.html history.html login.html "
                     "macros.html password.html receipt.html review.html",
    "app/templates/admin": "audit.html contribution_form.html contributions.html goal.html "
                           "member_form.html members.html reports.html",
    "app/static": "app.js logo.svg style.css",
}
RENAMED = {
    "app_init.py": "app/__init__.py",
    "member_dashboard.html": "app/templates/dashboard.html",
    "dashboard.html": "app/templates/admin/dashboard.html",
}

files = {name: f"{folder}/{name}".lstrip("/")
         for folder, names in LAYOUT.items() for name in names.split()}
files.update(RENAMED)
missing = [name for name in files if not Path(name).is_file()]
if missing:
    raise SystemExit("Missing files on GitHub: " + ", ".join(missing))
for source, target in files.items():
    destination = Path("site") / target
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
Path("site/app/routes/__init__.py").touch()
print(f"Folders rebuilt: {len(files)} files.")
