# Sandbox validation — 2026-11-25

Executed locally before the implementation commit:

- Python 3.11.2, Django 5.2.19.
- **56 tests passed** with an isolated, bundled PostgreSQL server using `python scripts/test_postgres.py`.
- SQLite: 50 passed, six PostgreSQL concurrency tests intentionally skipped.
- Application statement coverage: **89%**, excluding migration and test modules; services 96%.
- PostgreSQL concurrency coverage: last-unit stock contention, duplicate collection, duplicate reward release, refund versus release, duplicate payout reservation, duplicate transfer submission.
- Full lifecycle test: 15 collected orders → five-day holds → ₦1,050 buyer rewards → ₦105 payout fee → ₦945 transfer settlement.
- Ruff lint and formatting; migration drift check; fresh migrations; static collection; Django production security check; Git whitespace check.

Provider calls are mocked. No real payment, bank lookup, refund or transfer was made. No Northflank deployment or Docker build was performed in this sandbox. No browser automation/accessibility audit was performed; UI routes and forms were exercised using Django's HTTP test client.

Before launch, perform live-provider **test-mode** acceptance checks, actual-browser/mobile usability and pickup trials, container build/deploy smoke checks, SMTP verification, vendor verification/stock counts, production access/monitoring setup and legal/policy review. Existing databases require the separate migration/reconciliation checklist.
