from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlencode
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.utils import timezone
from . import exports, range_reports
from .access import manager_only
from .cash import cash_report, personal_payments
from .dates import date_input, date_label, following_month
from .forms import ReportRangeForm
from .models import Building, Unit
from .person_accounts import account_range
from .views import home, selected_month


@dataclass(frozen=True)
class ReportPeriod:
    first: date
    last: date

    @property
    def end(self):
        return self.last + timedelta(days=1)


def report_context(request, building):
    month = selected_month(request, building)
    defaults = {"from_date": date_input(max(month, building.start)),
                "to_date": date_input(following_month(month) - timedelta(days=1))}
    requested = "from_date" in request.GET or "to_date" in request.GET
    form = ReportRangeForm(request.GET if requested else defaults, ledger_start=building.start)
    context = {"range_form": form, "month": date_input(month, True), "month_title": date_label(month, True),
               "back": home(month)}
    if form.is_valid():
        period = ReportPeriod(form.cleaned_data["from_date"], form.cleaned_data["to_date"])
        context.update(period=period, range_query=urlencode({"month": context["month"],
                       "from_date": date_input(period.first), "to_date": date_input(period.last)}))
    return context


@manager_only
def unit_statement(request, pk):
    building = get_object_or_404(Building, pk=1)
    unit = get_object_or_404(Unit, pk=pk)
    context = report_context(request, building)
    context.update(unit=unit, prepared=timezone.localdate())
    if period := context.get("period"):
        data = range_reports.unit_statement(unit, period.first, period.end, building.start)
        context.update(data)
        if request.GET.get("format") == "xlsx":
            return exports.spreadsheet(period, f"unit-{unit.number}-statement", exports.unit_tables(data))
        if request.GET.get("format") == "pdf":
            from weasyprint import HTML

            html = render_to_string("ledger/unit_statement.html", {**context, "pdf": True})
            response = HttpResponse(HTML(string=html).write_pdf(), content_type="application/pdf")
            response["Content-Disposition"] = f'attachment; filename="unit-{unit.number}-statement.pdf"'
            return response
    return render(request, "ledger/unit_statement.html", context)


@manager_only
def unit_accounts(request, pk):
    building = get_object_or_404(Building, pk=1)
    unit = get_object_or_404(Unit, pk=pk)
    context = report_context(request, building)
    context.update(unit=unit, people=unit.people.order_by("role", "-start"))
    if period := context.get("period"):
        rows = account_range(unit, period.first, period.end, building.start, include_debts=True,
                             include_movements=True)
        context["rows"] = rows
        if request.GET.get("format") == "xlsx":
            tables = (*exports.account_tables(rows), *exports.debt_tables(rows))
            return exports.spreadsheet(period, f"unit-{unit.number}-accounts", tables)
    return render(request, "ledger/accounts.html", context)


@manager_only
def cash_dashboard(request):
    building = get_object_or_404(Building, pk=1)
    context = report_context(request, building)
    payables = list(personal_payments().filter(to_repay__gt=0).order_by("paid_on", "pk"))
    context.update(building=building, payables=payables, total_payables=sum(item.to_repay for item in payables))
    if period := context.get("period"):
        data = cash_report(building, period.first, period.end)
        context.update(data)
        if request.GET.get("format") == "xlsx":
            return exports.spreadsheet(period, "cash-ledger", exports.cash_tables(data))
    return render(request, "ledger/cash.html", context)


@manager_only
def balances(request):
    building = get_object_or_404(Building, pk=1)
    context = report_context(request, building)
    if period := context.get("period"):
        debtors, creditors = range_reports.balances(period.first, period.end, building.start)
        groups = [("بدهکاران", debtors), ("بستانکاران", creditors)]
        context["groups"] = [{"title": title, "rows": rows, "total": sum(row["amount"] for row in rows)}
                             for title, rows in groups]
        if request.GET.get("format") == "xlsx":
            tables = [(title, ("واحد", "حساب", "نقش", "مانده (تومان)"),
                       [(row["unit"].number, row["name"], row["role"], exports.tomans(row["amount"])) for row in rows])
                      for title, rows in groups]
            return exports.spreadsheet(period, "balances", tables)
    return render(request, "ledger/balances.html", context)


@manager_only
def expenses(request):
    building = get_object_or_404(Building, pk=1)
    context = report_context(request, building)
    if period := context.get("period"):
        data = range_reports.expenses_and_payables(period.first, period.end, building.start)
        context.update(data)
        if request.GET.get("format") == "xlsx":
            return exports.spreadsheet(period, "expenses-payables", exports.expense_tables(data))
    return render(request, "ledger/expense_report.html", context)
