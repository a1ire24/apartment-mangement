from django.db.models import BigIntegerField, F, Sum
from django.db.models.functions import Greatest
from .models import BillPayment, BillReimbursement, Deposit, UtilityBill


def bills_with_payments():
    return UtilityBill.objects.annotate(
        paid_total=Sum("payments__amount", default=0, output_field=BigIntegerField()),
    ).annotate(outstanding=Greatest(F("amount") - F("paid_total"), 0))


def personal_payments():
    return BillPayment.objects.filter(source__in=[BillPayment.Source.MANAGER, BillPayment.Source.OWNER]).annotate(
        repaid=Sum("reimbursements__amount", default=0, output_field=BigIntegerField()),
    ).annotate(to_repay=F("amount") - F("repaid")).select_related("bill__expense_type", "owner")


def total(rows):
    return rows.aggregate(amount=Sum("amount", default=0))["amount"]


def cash_report(building, first, end):
    deposits = Deposit.objects.filter(
        confirmed__isnull=False, void=False, unit__isnull=False,
        bank_date__gte=building.start, bank_date__lt=end,
    )
    payments = BillPayment.objects.filter(source=BillPayment.Source.CASH, paid_on__gte=building.start, paid_on__lt=end)
    reimbursements = BillReimbursement.objects.filter(paid_on__gte=building.start, paid_on__lt=end)
    opening = (building.cash_opening or 0) + total(deposits.filter(bank_date__lt=first))
    opening -= total(payments.filter(paid_on__lt=first)) + total(reimbursements.filter(paid_on__lt=first))

    movements = [
        {"date": item.bank_date, "amount": item.amount, "unit": item.unit,
         "person": item.person, "reference": item.reference,
         "label": f"واریز {item.unit}" + (f" · {item.person.name}" if item.person else "")}
        for item in deposits.filter(bank_date__gte=first).select_related("unit", "person").order_by("pk")
    ]
    incoming = sum(row["amount"] for row in movements)
    outgoing = 0
    for item in payments.filter(paid_on__gte=first).select_related("bill__expense_type").order_by("pk"):
        outgoing += item.amount
        movements.append({"date": item.paid_on, "amount": -item.amount, "bill": item.bill,
                          "reference": item.reference, "label": f"پرداخت قبض {item.bill.category_name}"})

    reimbursed = 0
    for item in reimbursements.filter(paid_on__gte=first).select_related("payment__bill__expense_type", "payment__owner").order_by("pk"):
        reimbursed += item.amount
        movements.append({"date": item.paid_on, "amount": -item.amount, "bill": item.payment.bill,
                          "reimbursement": item, "reference": item.reference,
                          "label": f"بازپرداخت به {item.payment.payer}"})

    running = opening
    movements.sort(key=lambda row: row["date"])
    for row in movements:
        running += row["amount"]
        row["balance"] = running
    return {"opening": opening, "incoming": incoming, "outgoing": outgoing,
            "reimbursed": reimbursed, "closing": running, "movements": movements}
