from django.db.models import Sum
from .dates import current_month, following_month, month_start
from .models import BillShare, Settlement, SettlementCorrection


def unit_totals(rows):
    return dict(rows.values_list("unit_id").annotate(total=Sum("amount")))


def active_bill_shares():
    return BillShare.objects.filter(bill__voided_at__isnull=True)


def actual_costs(month):
    return unit_totals(active_bill_shares().filter(bill__end__gte=month, bill__end__lt=following_month(month)))


def record_bill_corrections(dates, reason):
    for settlement in Settlement.objects.filter(month__in={month_start(day) for day in dates}):
        actual = actual_costs(settlement.month)
        posting_month = max(current_month(), following_month(settlement.month))
        while Settlement.objects.filter(month=posting_month).exists():
            posting_month = following_month(posting_month)
        for line in settlement.lines.annotate(corrected=Sum("corrections__amount")):
            delta = actual.get(line.unit_id, 0) - line.actual - (line.corrected or 0)
            if delta:
                SettlementCorrection.objects.create(line=line, month=posting_month, amount=delta, reason=reason)
