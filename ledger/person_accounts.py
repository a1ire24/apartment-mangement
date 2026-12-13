from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, timedelta
from django.utils import timezone
from .dates import balance, following_month, money, month_start
from .models import AccountAllocation, Charge, Deposit, Settlement, SettlementLine, SettlementCorrection
from .settlements import active_bill_shares


@dataclass(frozen=True)
class Obligation:
    unit_id: int
    day: date
    responsibility_month: date
    label: str
    amount: int
    assigned: dict


def obligations(start, end, units):
    unit_ids = [unit.pk for unit in units]
    period = {"month__gte": month_start(start), "month__lt": end}
    advances = dict(Charge.objects.filter(**period).values_list("month", "amount"))
    settled = set(Settlement.objects.filter(**period).values_list("month", flat=True))
    for month, amount in advances.items():
        for unit in units:
            yield Obligation(unit.pk, max(start, month), month, "شارژ علی‌الحساب", amount, {})
    shares = active_bill_shares().filter(unit_id__in=unit_ids, bill__end__gte=start, bill__end__lt=end)
    for share in shares.select_related("bill__expense_type").order_by("bill__end", "bill_id", "pk"):
        bill = share.bill
        month = month_start(bill.end)
        if month not in advances and month not in settled:
            assigned = {str(share.responsible_person_id): share.amount} if share.responsible_person_id else {}
            yield Obligation(share.unit_id, bill.end, month, bill.category_name, share.amount, assigned)
    lines = SettlementLine.objects.filter(unit_id__in=unit_ids, settlement__month__in=settled)
    for line in lines.select_related("settlement").order_by("pk"):
        month = line.settlement.month
        day = following_month(month) - timedelta(days=1)
        if day < end:
            yield Obligation(line.unit_id, day, month, "تعدیل تسویه", line.adjustment, line.person_amounts)
    corrections = SettlementCorrection.objects.filter(line__unit_id__in=unit_ids, **period)
    for item in corrections.select_related("line__settlement").order_by("pk"):
        yield Obligation(item.line.unit_id, max(start, item.month), item.line.settlement.month,
                         "اصلاحیهٔ تسویه", item.amount, item.person_amounts)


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


@dataclass(frozen=True)
class Movement:
    day: date
    label: str
    amount: int
    deposit_id: int | None = None


def debt_rows(movements):
    debts = []
    unpaid, credits = deque(), deque()
    for entry in movements:
        if entry.amount > 0:
            row = {"entry": entry, "remaining": entry.amount, "allocations": []}
            debts.append(row)
            unpaid.append(row)
        else:
            credits.append({"entry": entry, "remaining": -entry.amount})
        while unpaid and credits:
            debt, credit = unpaid[0], credits[0]
            applied = min(debt["remaining"], credit["remaining"])
            debt["remaining"] -= applied
            credit["remaining"] -= applied
            debt["allocations"].append({"entry": credit["entry"], "amount": applied})
            if not debt["remaining"]:
                unpaid.popleft()
            if not credit["remaining"]:
                credits.popleft()
    return debts, sum(credit["remaining"] for credit in credits)


def account_rows(unit, month, start, *, include_debts=False):
    return account_range(unit, month, following_month(month), start, include_debts=include_debts)


def account_range(unit, first, end, start, *, include_debts=False, include_movements=False):
    opening, due, received = defaultdict(int), defaultdict(int), defaultdict(int)
    rules = defaultdict(list)
    daily = set()
    for rule in AccountAllocation.objects.filter(person__unit=unit):
        if rule.days is not None:
            daily.add(rule.month)
        rules[rule.month].append((rule.person_id, rule.days if rule.days is not None else rule.percent))
    initial = split(unit.opening, rules[None])
    opening.update(initial)
    movements = defaultdict(list)
    # Allocate the change in each person's cumulative monthly share at each posting.
    # The month total keeps the same rounding when split into dated debt rows.
    cumulative = defaultdict(int)
    previous = defaultdict(dict)
    for item in sorted(obligations(start, end, [unit]), key=lambda item: item.day):
        allocated = defaultdict(int, {int(person_id): amount for person_id, amount in item.assigned.items()})
        residual = item.amount - sum(item.assigned.values())
        period = item.responsibility_month
        if residual:
            cumulative[period] += residual
            days = (following_month(period) - max(start, period)).days
            updated = split(cumulative[period], rules[period], days if period in daily else 100)
            for person, value in updated.items():
                allocated[person] += value - previous[period].get(person, 0)
            previous[period] = updated
        bucket = opening if item.day < first else due
        for person, amount in allocated.items():
            bucket[person] += amount
            if amount and (include_debts or (include_movements and item.day >= first)):
                movements[person].append(Movement(item.day, item.label, amount))
    deposits = Deposit.objects.filter(unit=unit, void=False, confirmed__isnull=False, bank_date__gte=start,
                                      bank_date__lt=end)
    for deposit in deposits.order_by("bank_date", "pk"):
        if deposit.bank_date < first:
            opening[deposit.person_id] -= deposit.amount
        else:
            received[deposit.person_id] += deposit.amount
        if include_debts or (include_movements and deposit.bank_date >= first):
            movements[deposit.person_id].append(Movement(deposit.bank_date, "واریز", -deposit.amount, deposit.pk))
    today = timezone.localdate()
    rows = []
    for person in [*unit.people.order_by("role", "-start", "pk"), None]:
        key = person.pk if person else None
        if key is None and not any(bucket[key] for bucket in (opening, due, received)) and not movements[key]:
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
        closing = opening[key] + due[key] - received[key]
        row = {"person": person, "label": label, "opening": balance(opening[key]),
               "due": balance(due[key]), "paid": money(received[key]),
               "closing": balance(closing), "opening_amount": opening[key], "due_amount": due[key],
               "received_amount": received[key], "closing_amount": closing}
        entries = sorted(movements[key], key=lambda entry: entry.day)
        if include_debts:
            debt_entries = [Movement(start, "ماندهٔ اولیه", initial[key]), *entries] if initial.get(key) else entries
            row["debts"], row["credit"] = debt_rows(debt_entries)
        if include_movements:
            running = opening[key]
            row["movements"] = []
            for entry in entries:
                if entry.day >= first:
                    running += entry.amount
                    row["movements"].append({"entry": entry, "balance": running})
        rows.append(row)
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
