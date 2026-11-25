# Installing the source ZIP into your local repository

The ZIP contains the complete project source at its root: `manage.py`, `accounts/`, `store/`, configuration, migrations, tests and documentation. It does not contain `.git`, `.env`, databases, installed dependencies or generated static files.

## 1. Protect your local work

In your existing repository, run `git status`. Commit or back up any local changes before extracting: matching source files will be overwritten. Back up any existing database as well. Do not delete your `.git` directory or your local `.env`.

## 2. Extract

Extract the **contents** of `sabi-zobo-app-source.zip` directly into your existing repository root, alongside its `.git` directory. Allow replacement of matching project source files. Do not create an extra nested `sabi-zobo-app/` directory. Ensure hidden files such as `.github/`, `.dockerignore` and `.env.example` are extracted too.

Your `.env` and database are not included in the ZIP and will not be replaced by it. Existing configuration may need new environment variables: compare it with `.env.example`. Existing databases require the review in `docs/MIGRATION.md` before applying migrations.

## 3. Set up locally (Windows PowerShell)

Requires Python 3.11 or 3.12. Run from your repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
# Only if you do NOT already have a .env:
Copy-Item .env.example .env
```

Edit `.env` for your environment. For a fresh local-only database, use `DEBUG=True`, `DB_ENGINE=sqlite` and a new development secret key. Then:

```powershell
python manage.py migrate
python manage.py createsuperuser
python manage.py test --settings=config.test_settings
python manage.py runserver
```

If PowerShell blocks activation, use `.\.venv\Scripts\python.exe` instead of `python` in subsequent commands; activation is optional. Never run migrations against an existing production database without the migration checklist and a tested backup.

For macOS/Linux setup, see `README.md`. SQLite skips the six PostgreSQL-specific concurrency tests. Use PostgreSQL for production and full locking verification.

## 4. Commit from your local repository

Review the extracted changes first:

```sh
git status
git diff --stat
git diff --check
git add .
git diff --cached --stat
git commit -m "Build vendor pickup store with transactional rewards and hardened payments"
```

Before committing, check that no credentials, databases, virtual environments or ZIP files are staged. Keep the downloaded ZIP outside the repository or inside the ignored `exports/` directory. Push only to your intended branch after reviewing its name with `git branch --show-current`.

## 5. Deployment

Read `docs/NORTHFLANK.md`, `docs/OPERATIONS.md` and `docs/VALIDATION.md`. Live payment acceptance, SMTP configuration and deployment are separate from source installation. No real Paystack keys or preconfigured admin passwords are supplied.
