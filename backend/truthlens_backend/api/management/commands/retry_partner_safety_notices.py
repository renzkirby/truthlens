"""Retry explicit batches of failed/pending institutional Safety notices."""
from django.core.management.base import BaseCommand, CommandError
from api.models import PartnerSafetyNotice
from api.partner_safety_notice_service import deliver_partner_safety_notices


class Command(BaseCommand):
    help = "Inspect or retry pending/failed institutional Safety notice delivery."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Actually deliver notices. Default is read-only.")
        parser.add_argument("--limit", type=int, default=50)

    def handle(self, *args, **options):
        limit = options["limit"]
        if limit < 1 or limit > 500:
            raise CommandError("Limit must be between 1 and 500.")
        rows = PartnerSafetyNotice.objects.filter(status__in=["PENDING", "FAILED"]).order_by("created_at", "id")
        ids = list(rows.values_list("pk", flat=True)[:limit])
        self.stdout.write(f"Pending/failed batch: {len(ids)}")
        self.stdout.write(f"Unavailable notices requiring governance follow-up: {PartnerSafetyNotice.objects.filter(status='UNAVAILABLE').count()}")
        if not options["apply"]:
            self.stdout.write("Read-only preview. Use --apply to attempt delivery.")
            return
        deliver_partner_safety_notices(ids)
        sent = PartnerSafetyNotice.objects.filter(pk__in=ids, status="SENT").count()
        self.stdout.write(f"Sent: {sent}/{len(ids)}")
