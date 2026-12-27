"""Database setup.  python manage.py init   (first run)
                    python manage.py reset  (wipe and reload the demo data)"""
import sys
from datetime import timedelta
from pathlib import Path

from app import create_app, db, security, services

ADMIN_PASSWORD = "Demo-Admin-2026"
MEMBER_PASSWORD = "Demo-Family-2026"

# All people are fictional.
PEOPLE = [
    ("Ruth Kyomuhendo", "admin", "admin", "Family treasurer"),
    ("Grace Nakato", "grace", "member", "Daughter"),
    ("Daniel Ssemakula", "daniel", "member", "Son"),
    ("Miriam Achieng", "miriam", "member", "Aunt"),
    ("Peter Okello", "peter", "member", "Uncle"),
    ("Sarah Namubiru", "sarah", "member", "Cousin"),
    ("Joseph Tumwine", "joseph", "member", "Father"),
]
# username: (monthly amount, months saved)
PLAN = {"grace": (100_000, 6), "daniel": (50_000, 5), "miriam": (150_000, 6),
        "peter": (80_000, 4), "sarah": (50_000, 3), "joseph": (200_000, 6)}


def seed(conn):
    ids = {}
    for name, username, role, relationship in PEOPLE:
        password = ADMIN_PASSWORD if role == "admin" else MEMBER_PASSWORD
        cur = conn.execute(
            "INSERT INTO users (full_name, username, password_hash, role, relationship, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (name, username, security.hash_password(password), role, relationship, services.now()))
        ids[username] = cur.lastrowid
    admin = {"id": ids["admin"], "full_name": "Ruth Kyomuhendo"}
    methods = services.ADMIN_METHODS
    for n, (username, (amount, months)) in enumerate(PLAN.items()):
        for back in range(months, 0, -1):
            day = services.today() - timedelta(days=30 * back - n * 2)
            services.add_contribution(
                conn, member_id=ids[username], amount=amount, on_date=day.isoformat(),
                method=methods[(n + back) % 3], status="confirmed", origin="admin",
                actor_id=admin["id"], note="Demo monthly saving")
    for username, amount, ago, status, reason in (
            ("grace", 100_000, 2, "pending", ""), ("peter", 80_000, 4, "pending", ""),
            ("daniel", 50_000, 9, "rejected", "Demo: deposit slip did not match")):
        ref = services.add_contribution(
            conn, member_id=ids[username], amount=amount,
            on_date=(services.today() - timedelta(days=ago)).isoformat(),
            method="Bank deposit", status=status, origin="admin", actor_id=admin["id"],
            note="Demo contribution")
        conn.execute("UPDATE contributions SET status_reason=? WHERE receipt_ref=?", (reason, ref))
    conn.execute("INSERT INTO goal VALUES (1, ?, ?, ?)",
                 ("Family Emergency and Land Fund (demo)", 10_000_000,
                  f"{services.today().year + 1}-12-31"))
    services.audit(conn, admin, "Loaded demo data", "database")


def init_database(path):
    conn = db.connect(path)
    try:
        db.create_schema(conn)
        conn.execute("BEGIN")
        seed(conn)
        conn.execute("COMMIT")
    finally:
        conn.close()


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) == 2 else ""
    path = Path(create_app().config["DATABASE"])
    if command == "init" and path.exists():
        sys.exit("Database already exists. Use 'python manage.py reset' to start again.")
    if command not in ("init", "reset"):
        sys.exit(__doc__)
    if command == "reset":
        for suffix in ("", "-wal", "-shm"):
            Path(str(path) + suffix).unlink(missing_ok=True)
    init_database(str(path))
    print("Demo database ready.")
    print(f"  Admin:  admin / {ADMIN_PASSWORD}")
    print(f"  Member: grace / {MEMBER_PASSWORD}  (also daniel, miriam, peter, sarah, joseph)")
