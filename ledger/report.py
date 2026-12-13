from django.db.models import Sum
from django.utils import timezone
from .dates import balance, money, date_label, following_month
from .models import BillShare, Charge, Deposit, Unit


def report(month):
    end = following_month(month)
    charges = Charge.objects.filter(month__lt=month).aggregate(total=Sum("amount"))["total"] or 0
    charge = Charge.objects.filter(month=month).first()
    paid = Deposit.objects.filter(void=False, confirmed__isnull=False)
    def totals(rows):
        return dict(rows.values_list("unit_id").annotate(total=Sum("amount")))
    prior = totals(paid.filter(bank_date__lt=month))
    current = totals(paid.filter(bank_date__gte=month, bank_date__lt=end))
    past_bills = totals(BillShare.objects.filter(bill__end__lt=month))
    month_bills = totals(BillShare.objects.filter(bill__end__gte=month, bill__end__lt=end))
    rows = []
    fee = charge.amount if charge else 0
    for unit in Unit.objects.order_by("number"):
        opening = unit.opening + past_bills.get(unit.pk, 0) + charges - prior.get(unit.pk, 0)
        received = current.get(unit.pk, 0)
        bills = month_bills.get(unit.pk, 0)
        closing = opening + fee + bills - received
        rows.append({"unit":unit, "opening":balance(opening), "charge":money(fee),
                     "bills":money(bills), "paid":money(received), "closing":balance(closing), "credit":closing < 0})
    return charge, rows


def statement(month, row):
    return "\n".join([f"خلاصه‌حساب {row['unit']} — {date_label(month, True)}",
                      f"ماندهٔ اول ماه: {row['opening']}", f"شارژ ماه: {row['charge']} تومان",
                      *([f"سهم قبوض: {row['bills']} تومان"] if row['bills'] != money(0) else []),
                      f"واریزی تأییدشده: {row['paid']} تومان", f"ماندهٔ پایان ماه: {row['closing']}",
                      f"تاریخ تهیه: {date_label(timezone.localdate())}"])
