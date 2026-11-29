import subprocess
import sys

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Starts one foreground Celery worker for local development"

    def handle(self, *args, **kwargs):
        pidfile = settings.BASE_DIR / ".celery-local.pid"
        self.stdout.write(self.style.SUCCESS("Starting Celery worker..."))
        self.stdout.write(
            f"PID lock: {pidfile} (Ctrl+C stops this worker before starting another.)"
        )

        celery_cmd = [
            sys.executable,
            "-m",
            "celery",
            "-A",
            "truthlens_backend",
            "worker",
            "--loglevel=info",
            "--pool=solo",
            "--hostname=truthlens-local@%h",
            f"--pidfile={pidfile}",
        ]

        try:
            completed = subprocess.run(
                celery_cmd,
                cwd=str(settings.BASE_DIR),
                check=False,
            )
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("Celery worker stopped."))
            return
        except Exception as exc:
            self.stderr.write(
                self.style.ERROR(f"Failed to start Celery worker: {exc}")
            )
            return

        if completed.returncode:
            self.stderr.write(
                self.style.ERROR(
                    "Celery worker exited with an error. If another local worker "
                    "is already running, stop it before starting a new one."
                )
            )
