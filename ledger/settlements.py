from collections import Counter, defaultdict
from django.db.models import Sum
from .dates import current_month, following_month, month_start
from .models import BillShare, Settlement, SettlementCorrection


def unit_totals(rows):
    return dict(rows.values_list("unit_id").annotate(total=Sum("amount")))


def active_bill_shares():
    return BillShare.objects.filter(bill__voided_at__isnull=True)


def actual_costs(month, start):
    shares = active_bill_shares().filter(bill__end__gte=max(month, start), bill__end__lt=following_month(month))
    totals = defaultdict(int)
    person_amounts = defaultdict(dict)
    grouped = shares.values_list("unit_id", "responsible_person_id").annotate(total=Sum("amount"))
    for unit_id, person_id, amount in grouped:
        totals[unit_id] += amount
        if person_id is not None and amount:
            person_amounts[unit_id][str(person_id)] = amount
    return totals, person_amounts


def record_bill_corrections(dates, reason, start):
    for settlement in Settlement.objects.filter(month__in={month_start(day) for day in dates}):
        actual, person_amounts = actual_costs(settlement.month, start)
        posting_month = max(current_month(), following_month(settlement.month))
        while Settlement.objects.filter(month=posting_month).exists():
            posting_month = following_month(posting_month)
        for line in settlement.lines.prefetch_related("corrections"):
            delta = actual[line.unit_id] - line.actual
            person_deltas = Counter(person_amounts[line.unit_id])
            person_deltas.subtract(line.person_amounts)
            for correction in line.corrections.all():
                delta -= correction.amount
                person_deltas.subtract(correction.person_amounts)
            changed_people = {person_id: amount for person_id, amount in person_deltas.items() if amount}
            if delta or changed_people:
                SettlementCorrection.objects.create(line=line, month=posting_month, amount=delta,
                                                    person_amounts=changed_people, reason=reason)
