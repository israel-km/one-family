# One Family

A working **demo** of a family savings website. All people and transactions are fictional.
**No real money moves.** MTN and Airtel Mobile Money are **not** connected.

## Set up (needs Python 3.10 or newer)

macOS / Linux:

    cd one-family
    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    python manage.py init
    python run.py

Windows (PowerShell):

    cd one-family
    py -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\python manage.py init
    .venv\Scripts\python run.py

Open http://127.0.0.1:5000. Installing needs internet once; after that it runs offline.

| Command | What it does |
|---|---|
| `python manage.py init` | Creates the database and loads demo data (first run only) |
| `python manage.py reset` | **Erases everything** and reloads the demo data |
| `python -m unittest discover -s tests -v` | Runs the tests |

Stop the server before running `reset`. Run it before each presentation so sample dates are recent.

## Demo logins

| Role | Username | Password |
|---|---|---|
| Administrator | `admin` | `Demo-Admin-2026` |
| Family member | `grace` | `Demo-Family-2026` |

Also members: `daniel`, `miriam`, `peter`, `sarah`, `joseph` (member password).
These passwords are public. Never put real information into a database that has them.

## Showing it on phones

Copy `.env.example` to `.env`, set `HOST=0.0.0.0`, restart, and on a phone on the same
Wi-Fi open `http://<computer's IP address>:5000`. This is plain HTTP, so only do it on a
trusted home network, with demo data.

## Technology and why

| Choice | Reason |
|---|---|
| Python + Flask | Small, widely known, easy to read and change |
| SQLite | A real database in one file, with no database server to install |
| Server-rendered pages (Jinja) | Permissions are decided in one place; no build step; light on phones |
| Plain CSS, very little JavaScript | Quick to load, no outside services or tracking; main flows work without JavaScript |
| Werkzeug password hashing (scrypt, or PBKDF2 as fallback) | Passwords are salted and hashed, never stored as text |

## Layout

    app/__init__.py   app setup and configuration
    app/schema.sql    database tables and safeguards
    app/services.py   business rules (amounts, balances, statuses, audit)
    app/security.py   sign-in, sessions, CSRF, role checks, headers
    app/routes/       auth, member and admin pages
    app/templates/    page layouts
    app/static/       styles, logo, small script
    manage.py         database setup and demo data
    tests/            automated checks of the main flows

The database and the generated secret key live in `instance/`, which is not shared or committed.

## Rules built in

- Only **confirmed** contributions count towards balances and the goal.
- Status changes: pending → confirmed or rejected; confirmed → reversed. Rejected and
  reversed are final. Rejecting or reversing needs a reason.
- Contributions are never deleted. Accounts are deactivated, not deleted.
- A member's own contribution always starts as pending.

## Security

- Every page checks sign-in and role on the server. A member asking for another member's
  receipt gets "not found".
- CSRF tokens on all forms; HttpOnly, SameSite cookies; 30-minute idle sign-out.
- Five wrong passwords lock that username from that network address for 15 minutes.
- New and reset passwords are temporary and must be changed at next sign-in.
- Input is validated, database queries are parameterised, page output is escaped, and
  CSV cells are protected against spreadsheet formulas.
- Admin changes and demo submissions are written to an audit trail that the app cannot edit.

## Testing done

10 automated tests pass: sign-in and lockout, password hashing, role permissions and
privacy between members, CSRF, pending → confirmed → reversed balances, double submission,
bad input, adding/editing/deactivating members with audit entries, and reports.
The presentation flow was also run in a Chromium browser at 360px and 1280px widths.

Not tested: real phones, Safari, Firefox, screen readers, Windows or macOS setup,
heavy simultaneous use. No independent security review has been done.

## Limitations (before any real use)

- Not hosted. `run.py` uses Flask's development server. Real use needs a production
  server, HTTPS (`COOKIE_SECURE=1`), `DEMO_MODE=0`, and a fresh database without demo accounts
  (this needs a small "create first admin" command, which is not yet built).
- No real payments, mobile money, bank links, SMS or email.
- No self-service "forgot password": an admin resets it. If the only admin is locked out,
  there is no recovery tool.
- No two-factor sign-in, automatic backups or database encryption.
- One admin can both record and confirm money. No second approval.
- No withdrawals, loans, interest, penalties or expenses.
- Someone with access to the database file can alter it; the audit protections only
  guard against changes through normal use.
- Family members can see the group goal **total**, though not anyone's individual figures.
- Handling real money or personal data may bring legal duties in Uganda, including data
  protection and rules on savings groups. Get local advice first.

## Putting the demo online (Render, free plan)

1. Push this folder to a GitHub repository, with `render.yaml` at the top level.
2. Sign up at https://render.com with GitHub.
3. Choose **New > Blueprint**, select the repository and apply.
4. Share the `https://….onrender.com` address Render shows.

On the free plan the site sleeps after 15 minutes without visitors and takes about a minute
to wake. Its database is wiped on sleep, restart or redeploy, then reloaded with demo data.
Anyone with the link can sign in with the demo accounts, including as admin, so type
nothing real into it. `PUBLIC_DEMO=1` stops visitors changing the demo accounts' logins.
