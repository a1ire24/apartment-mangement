from collections import defaultdict
from datetime import timedelta
from django.utils import timezone
from .dates import balance, following_month, money, month_start
from .models import AccountAllocation, Charge, Deposit, Settlement, SettlementLine, SettlementCorrection
from .settlements import active_bill_shares


def obligations(end, units):
    """Yield (unit, posting month, responsibility month, total rials, explicit amounts by person)."""
    unit_ids = [unit.pk for unit in units]
    advances = dict(Charge.objects.filter(month__lt=end).values_list("month", "amount"))
    settled = set(Settlement.objects.filter(month__lt=end).values_list("month", flat=True))
    for month, amount in advances.items():
        for unit in units:
            yield unit.pk, month, month, amount, {}
    for share in active_bill_shares().filter(unit_id__in=unit_ids, bill__end__lt=end).select_related("bill"):
        month = month_start(share.bill.end)
        if month not in advances and month not in settled:
            assigned = {str(share.responsible_person_id): share.amount} if share.responsible_person_id else {}
            yield share.unit_id, month, month, share.amount, assigned
    for line in SettlementLine.objects.filter(unit_id__in=unit_ids, settlement__month__lt=end).select_related("settlement"):
        month = line.settlement.month
        yield line.unit_id, month, month, line.adjustment, line.person_amounts
    for item in SettlementCorrection.objects.filter(line__unit_id__in=unit_ids, month__lt=end).select_related("line__settlement"):
        yield item.line.unit_id, item.month, item.line.settlement.month, item.amount, item.person_amounts


def split(amount, allocations, denominator=100):
    weights = {person: percent for person, percent in allocations}
    leftover = denominator - sum(weights.values())
    if leftover:
        weights[None] = leftover
    parts = {person: divmod(abs(amount) * weight, denominator) for person, weight in weights.items()}
    rounded = {person: whole for person, (whole, _) in parts.items()}
    remaining = abs(amount) - sum(rounded.values())
    order = sorted(parts, key=lambda person: (-parts[person][1], person is None, person or 0))
    for person in order[:remaining]:
        rounded[person] += 1
    return {person: value if amount >= 0 else -value for person, value in rounded.items()}


def account_rows(unit, month):
    end = following_month(month)
    opening, due, received = defaultdict(int), defaultdict(int), defaultdict(int)
    rules = defaultdict(list)
    daily = set()
    for rule in AccountAllocation.objects.filter(person__unit=unit):
        if rule.days is not None:
            daily.add(rule.month)
        rules[rule.month].append((rule.person_id, rule.days if rule.days is not None else rule.percent))
    opening.update(split(unit.opening, rules[None]))
    # Post explicit shares directly and apply monthly rules to the remaining amount.
    # Split the cumulative remainder so later adjustments preserve rounding.
    events = defaultdict(lambda: defaultdict(int))
    for _, posted, responsible, amount, assigned in obligations(end, [unit]):
        bucket = opening if posted < month else due
        for person_id, value in assigned.items():
            bucket[int(person_id)] += value
        events[responsible][posted] += amount - sum(assigned.values())
    for responsible, postings in events.items():
        cumulative = 0
        previous = {}
        for posted, amount in sorted(postings.items()):
            cumulative += amount
            denominator = (following_month(responsible) - responsible).days if responsible in daily else 100
            updated = split(cumulative, rules[responsible], denominator)
            bucket = opening if posted < month else due
            for person, value in updated.items():
                bucket[person] += value - previous.get(person, 0)
            previous = updated
    deposits = Deposit.objects.filter(unit=unit, void=False, confirmed__isnull=False, bank_date__lt=end)
    for deposit in deposits:
        if deposit.bank_date < month:
            opening[deposit.person_id] -= deposit.amount
        else:
            received[deposit.person_id] += deposit.amount
    today = timezone.localdate()
    rows = []
    for person in [*unit.people.order_by("role", "-start", "pk"), None]:
        key = person.pk if person else None
        if key is None and not any(bucket[key] for bucket in (opening, due, received)):
            continue
        if person is None:
            label = "بدون انتساب"
        elif person.role == person.Role.OWNER:
            label = "مالک"
        elif person.start > today:
            label = "ساکن آینده"
        elif person.end and person.end <= today:
            label = "ساکن قبلی"
        else:
            label = "ساکن فعلی"
        rows.append({"person": person, "label": label, "opening": balance(opening[key]),
                     "due": balance(due[key]), "paid": money(received[key]),
                     "closing": balance(opening[key] + due[key] - received[key])})
    return rows


def suggested_days(people, start, end):
    weights = defaultdict(int)
    day = start
    while day < end:
        active = [p for p in people if p.start <= day and (p.end is None or day < p.end)]
        responsible = next((p for p in active if p.role == p.Role.RESIDENT), None)
        if responsible is None:
            responsible = next((p for p in active if p.role == p.Role.OWNER), None)
        if responsible:
            weights[responsible.pk] += 1
        day += timedelta(days=1)
    return dict(weights)
