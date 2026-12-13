from collections import defaultdict
from django.db.models import BigIntegerField, Q, Sum
from .allocation import METHODS
from .models import Deposit, Unit, UtilityBill
from .person_accounts import account_range, obligations
from .settlements import active_bill_shares


def account_name(row):
    return row["person"].name if row["person"] else row["label"]


def share_breakdown(share):
    unit_number = str(share.unit.number)
    return [
        {"method": METHODS.get(part["method"], part["method"]), "percent": part["percent"],
         "basis": part["basis"].get(unit_number), "amount": part["shares"].get(unit_number, 0)}
        for part in share.bill.allocation_config.get("details", [])
    ]


def unit_statement(unit, first, end, ledger_start):
    opening, due, received = unit.opening, 0, 0
    movements = []
    for item in obligations(ledger_start, end, [unit]):
        if item.day < first:
            opening += item.amount
        elif item.amount:
            due += item.amount
            movements.append({"date": item.day, "label": item.label, "amount": item.amount})
    deposits = Deposit.objects.filter(unit=unit, bank_date__gte=ledger_start, bank_date__lt=end,
                                      confirmed__isnull=False, void=False)
    for deposit in deposits.select_related("person").order_by("bank_date", "pk"):
        if deposit.bank_date < first:
            opening -= deposit.amount
        else:
            received += deposit.amount
            movements.append({"date": deposit.bank_date, "label": "واریز تأییدشده", "amount": -deposit.amount,
                              "detail": deposit.person.name if deposit.person else "", "reference": deposit.reference})
    running = opening
    movements.sort(key=lambda row: row["date"])
    for row in movements:
        running += row["amount"]
        row["balance"] = running
    shares = active_bill_shares().filter(unit=unit, bill__end__gte=first, bill__end__lt=end).select_related(
        "bill__expense_type", "responsible_person", "unit",
    ).order_by("bill__end", "bill_id")
    return {"opening": opening, "due": due, "received": received, "closing": running, "movements": movements,
            "accounts": account_range(unit, first, end, ledger_start),
            "shares": [{"share": share, "breakdown": share_breakdown(share)} for share in shares]}


def balances(first, end, ledger_start):
    debtors, creditors = [], []
    for unit in Unit.objects.order_by("number"):
        for row in account_range(unit, first, end, ledger_start):
            amount = row["closing_amount"]
            if amount:
                target = debtors if amount > 0 else creditors
                target.append({"unit": unit, "name": account_name(row), "role": row["label"],
                               "amount": abs(amount)})
    debtors.sort(key=lambda row: -row["amount"])
    creditors.sort(key=lambda row: -row["amount"])
    return debtors, creditors


def expenses_and_payables(first, end, ledger_start):
    bills = UtilityBill.objects.filter(voided_at__isnull=True, end__gte=ledger_start, end__lt=end)
    bills = bills.select_related("expense_type").annotate(
        paid_to_date=Sum("payments__amount", filter=Q(payments__paid_on__lt=end), default=0,
                         output_field=BigIntegerField()),
    ).order_by("end", "pk")
    expenses, payables = [], []
    category_totals = defaultdict(int)
    supplier_totals = defaultdict(int)
    for bill in bills:
        supplier = bill.supplier or "ثبت نشده"
        row = {"bill": bill, "category": bill.category_name, "supplier": supplier, "amount": bill.amount,
               "paid": bill.paid_to_date, "unpaid": max(0, bill.amount - bill.paid_to_date)}
        if bill.end >= first:
            expenses.append(row)
            category_totals[row["category"]] += bill.amount
        if row["unpaid"]:
            payables.append(row)
            supplier_totals[supplier] += row["unpaid"]
    return {"expenses": expenses, "payables": payables, "categories": sorted(category_totals.items()),
            "suppliers": sorted(supplier_totals.items()), "total_expenses": sum(category_totals.values()),
            "total_payables": sum(supplier_totals.values())}
