import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor

from store.readiness import readiness_checks


class Command(BaseCommand):
    help = "Read-only, secret-free readiness report. Does not call providers, send email, or prove delivery."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", dest="as_json")
        parser.add_argument(
            "--check-db", action="store_true", help="Perform a read-only DB/migration probe."
        )
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit nonzero on configuration warnings or failed DB probe. Manual checks remain unverified.",
        )

    def handle(self, *args, **options):
        report = readiness_checks()
        if options["check_db"]:
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1")
                    cursor.fetchone()
                executor = MigrationExecutor(connection)
                outstanding = bool(executor.migration_plan(executor.loader.graph.leaf_nodes()))
                row = {
                    "name": "db_probe",
                    "status": "warning" if outstanding else "pass",
                    "message": "Database reachable; unapplied migrations exist."
                    if outstanding
                    else "Database reachable; no unapplied migrations.",
                }
            except DatabaseError:
                row = {
                    "name": "db_probe",
                    "status": "warning",
                    "message": "Database probe failed. Review private server logs and connection configuration.",
                }
            report["checks"].append(row)
        report["configuration_ok"] = not any(row["status"] == "warning" for row in report["checks"])
        report["externally_verified"] = False
        if options["as_json"]:
            self.stdout.write(json.dumps(report, indent=2))
        else:
            self.stdout.write(f"Paystack mode: {report['paystack_mode']}")
            for row in report["checks"]:
                self.stdout.write(f"{row['status'].upper()}: {row['name']} — {row['message']}")
            self.stdout.write(
                "Read-only report; external delivery and scheduler execution remain UNVERIFIED."
            )
        if options["strict"] and not report["configuration_ok"]:
            raise CommandError(
                "Configuration needs attention. Manual acceptance checks are still required."
            )
