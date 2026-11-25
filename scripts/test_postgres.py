"""Optional isolated PostgreSQL test runner: pip install pgserver; python scripts/test_postgres.py.

Creates an ephemeral local PostgreSQL cluster and destroys it on exit. No cloud credentials.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pgserver

with tempfile.TemporaryDirectory(prefix="sabi-test-pg-") as directory:
    server = pgserver.get_server(Path(directory), cleanup_mode="delete")
    env = {
        **os.environ,
        "DEBUG": "True",
        "DB_ENGINE": "postgresql",
        "DB_NAME": "postgres",
        "DB_USER": "postgres",
        "DB_PASSWORD": "",
        "DB_HOST": directory,
        "DB_PORT": "5432",
        "DB_SSLMODE": "disable",
    }
    try:
        result = subprocess.run(
            [
                sys.executable,
                "manage.py",
                "test",
                "--settings=config.test_settings",
                "--noinput",
                *sys.argv[1:],
            ],
            env=env,
        )
    finally:
        server.cleanup()
    sys.exit(result.returncode)
