"""Account quota slots. Each INSERT is an atomic SQLite write statement."""
import time

from django.conf import settings
from django.db import IntegrityError, OperationalError, connection, transaction
from django.utils import timezone

from web.models import QuotaReservation, SpecDraft


class QuotaBusy(Exception):
    pass


def quota_today():
    return timezone.localdate(timezone=timezone.get_default_timezone())


def allowance(user):
    limit = max(0, settings.APPFORGE_DAILY_GENERATION_LIMIT)
    used = QuotaReservation.objects.filter(owner=user, quota_date=quota_today()).count()
    return max(0, limit - used), limit


def reserve(draft):
    """Return True if this draft has a slot; never replace an older date."""
    limit = max(0, settings.APPFORGE_DAILY_GENERATION_LIMIT)
    date = quota_today()
    table = connection.ops.quote_name(QuotaReservation._meta.db_table)
    for attempt in range(5):
        try:
            if QuotaReservation.objects.filter(draft_id=draft.pk, owner_id=draft.owner_id).exists():
                return True
            for slot in range(1, limit + 1):
                try:
                    with transaction.atomic():
                        with connection.cursor() as cursor:
                            cursor.execute(
                                f"INSERT INTO {table} (owner_id, draft_id, quota_date, slot, created_at) "
                                f"SELECT %s, %s, %s, %s, %s WHERE "
                                f"(SELECT COUNT(*) FROM {table} WHERE owner_id = %s AND quota_date = %s) < %s "
                                f"AND NOT EXISTS (SELECT 1 FROM {table} WHERE owner_id = %s AND quota_date = %s AND slot = %s) "
                                f"AND NOT EXISTS (SELECT 1 FROM {table} WHERE draft_id = %s)",
                                [draft.owner_id, draft.pk, date, slot, timezone.now(), draft.owner_id, date, limit,
                                 draft.owner_id, date, slot, draft.pk],
                            )
                            inserted = cursor.rowcount
                    if inserted:
                        return True
                except IntegrityError:
                    pass
                if QuotaReservation.objects.filter(draft_id=draft.pk, owner_id=draft.owner_id).exists():
                    return True
            return False
        except OperationalError as exc:
            if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                raise
            if attempt == 4:
                raise QuotaBusy from exc
            time.sleep(0.05 * (attempt + 1))
    return False


def fail_preparation(draft):
    """Transition and release together; repeated calls cannot release twice."""
    for attempt in range(5):
        try:
            with transaction.atomic():
                changed = SpecDraft.objects.filter(pk=draft.pk, owner_id=draft.owner_id, state="preparing").update(
                    state="preparation_failed", spec=None, error_message="SPEC_GENERATION_FAILED", updated_at=timezone.now())
                if changed:
                    QuotaReservation.objects.filter(draft_id=draft.pk, owner_id=draft.owner_id).delete()
            return
        except OperationalError as exc:
            if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                raise
            if attempt == 4:
                raise QuotaBusy from exc
            time.sleep(0.05 * (attempt + 1))
