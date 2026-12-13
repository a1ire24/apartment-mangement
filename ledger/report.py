from collections import defaultdict
from django.db.models import Sum
from django.utils import timezone
from .dates import balance, money, date_label, following_month
from .models import Charge, Deposit, Settlement, SettlementLine, SettlementCorrection, Unit
from .person_accounts import obligations
from .settlements import active_bill_shares, unit_totals


def report(month, start):
    end = following_month(month)
    charge = Charge.objects.filter(month=month).first()
    paid = Deposit.objects.filter(void=False, confirmed__isnull=False, bank_date__gte=start)
    prior = unit_totals(paid.filter(bank_date__lt=month))
    current = unit_totals(paid.filter(bank_date__gte=month, bank_date__lt=end))
    active_shares = active_bill_shares()
    units = list(Unit.objects.order_by("number"))
    past_due, current_due = defaultdict(int), defaultdict(int)
    for item in obligations(start, end, units):
        bucket = past_due if item.day < month else current_due
        bucket[item.unit_id] += item.amount
    month_bills = unit_totals(active_shares.filter(bill__end__gte=max(start, month), bill__end__lt=end))
    lines = SettlementLine.objects.select_related("unit")
    settled = Settlement.objects.filter(month=month).exists()
    settled_lines = {line.unit_id: line for line in lines.filter(settlement__month=month)}
    corrections = SettlementCorrection.objects.values_list("line__unit_id")
    current_corrections = dict(corrections.filter(month=month).annotate(total=Sum("amount")))
    rows = []
    fee = charge.amount if charge else 0
    for unit in units:
        opening = unit.opening + past_due[unit.pk] - prior.get(unit.pk, 0)
        received = current.get(unit.pk, 0)
        bills = month_bills.get(unit.pk, 0)
        line = settled_lines.get(unit.pk)
        adjustment = line.adjustment if line else 0
        posted = current_corrections.get(unit.pk, 0)
        closing = opening + current_due[unit.pk] - received
        rows.append({"unit":unit, "opening":balance(opening), "charge":money(fee),
                     "bills":money(line.actual if line else bills), "adjustment":signed_money(adjustment),
                     "show_adjustment": settled, "correction":signed_money(posted), "has_correction":bool(posted), "paid":money(received), "closing":balance(closing), "credit":closing < 0})
    return charge, rows


def signed_money(amount):
    return ("−" if amount < 0 else "+" if amount > 0 else "") + money(amount)


def statement(month, row, accounts=()):
    return "\n".join([f"خلاصه‌حساب {row['unit']} — {date_label(month, True)}",
                      f"ماندهٔ اول ماه: {row['opening']}", f"شارژ ماه: {row['charge']} تومان",
                      *([f"سهم قبوض: {row['bills']} تومان"] if row['bills'] != money(0) else []),
                      *([f"تعدیل تسویه: {row['adjustment']} تومان"] if row["show_adjustment"] else []),
                      *([f"اصلاحیهٔ دوره‌های قبل: {row['correction']} تومان"] if row["has_correction"] else []),
                      f"واریزی تأییدشده: {row['paid']} تومان", f"ماندهٔ پایان ماه: {row['closing']}",
                      *[f"{a['person'].name if a['person'] else a['label']} — "
                        f"واریزی {a['paid']} تومان · مانده {a['closing']}" for a in accounts],
                      f"تاریخ تهیه: {date_label(timezone.localdate())}"])
