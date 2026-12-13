from django.utils import timezone
from .models import ExpenseRevision


def responsibility_snapshot(person):
    if person:
        return {"id": person.pk, "name": person.name, "role": person.get_role_display()}
    return None


def expense_snapshot(bill):
    return {
        "category": bill.category_name,
        "type": f"type:{bill.expense_type_id}" if bill.expense_type_id else bill.utility,
        "start": bill.start.isoformat(),
        "end": bill.end.isoformat(),
        "amount": bill.amount,
        "source": bill.source,
        "supplier": bill.supplier,
        "voided": bill.voided_at is not None,
        "allocation": bill.allocation_config,
        "shares": [
            {"unit_id": share.unit_id, "number": share.unit.number, "amount": share.amount,
             "responsibility": responsibility_snapshot(share.responsible_person)}
            for share in bill.shares.select_related("unit", "responsible_person").order_by("unit__number")
        ],
    }


def ensure_baseline(bill):
    if not bill.revisions.exists():
        ExpenseRevision.objects.create(bill=bill, number=1, kind=ExpenseRevision.Kind.BASELINE,
                                       snapshot=expense_snapshot(bill))


def record_revision(bill, kind, reason=""):
    latest = bill.revisions.first()
    ExpenseRevision.objects.create(bill=bill, number=latest.number + 1 if latest else 1,
                                   kind=kind, reason=reason, recorded_at=timezone.now(),
                                   snapshot=expense_snapshot(bill))
