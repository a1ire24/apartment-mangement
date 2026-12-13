from decimal import Decimal
from io import BytesIO
from django.http import HttpResponse
from xlsxwriter import Workbook
from .dates import date_input
from .range_reports import account_name


def tomans(amount):
    value = Decimal(amount) / 10
    # Excel preserves 15 significant digits in numeric cells.
    return value if len(value.normalize().as_tuple().digits) <= 15 else format(value, "f")


def spreadsheet(period, filename, tables):
    output = BytesIO()
    options = {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    with Workbook(output, options) as workbook:
        rtl = {"reading_order": 2, "align": "right", "valign": "vcenter"}
        title_format = workbook.add_format({**rtl, "bold": True, "font_size": 14, "font_color": "#173E3D"})
        heading = workbook.add_format({**rtl, "bold": True, "bg_color": "#E8F0EC"})
        text_format = workbook.add_format(rtl)
        wrapped = workbook.add_format({**rtl, "text_wrap": True})
        whole = workbook.add_format({"num_format": "#,##0", "valign": "vcenter"})
        fractional = workbook.add_format({"num_format": "#,##0.0", "valign": "vcenter"})
        for title, headers, rows in tables:
            sheet = workbook.add_worksheet(title)
            sheet.right_to_left()
            sheet.write_string(0, 0, title, title_format)
            sheet.write_string(1, 0, f"از {date_input(period.first)} تا {date_input(period.last)}", text_format)
            sheet.write_row(3, 0, headers, heading)
            sheet.freeze_panes(4, 0)
            widths = [max(18, len(header) + 3) for header in headers]
            widths[0] = max(widths[0], 28)
            last_row = 3
            for last_row, row in enumerate(rows, start=4):
                max_text = 0
                for column, value in enumerate(row):
                    cell_format = None
                    if isinstance(value, Decimal):
                        cell_format = whole if value == value.to_integral_value() else fractional
                    elif isinstance(value, str):
                        max_text = max(max_text, len(value))
                        cell_format = wrapped if len(value) > 55 else text_format
                    sheet.write(last_row, column, value, cell_format)
                    widths[column] = min(58, max(widths[column], len(str(value)) + 3))
                if max_text > 55:
                    sheet.set_row(last_row, 16 * ((max_text + 54) // 55))
            for column, width in enumerate(widths):
                sheet.set_column(column, column, width)
            if last_row > 3:
                sheet.autofilter(3, 0, last_row, len(headers) - 1)
    response = HttpResponse(output.getvalue(),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{filename}.xlsx"'
    return response


def account_tables(accounts):
    summary = ("ماندهٔ حساب‌ها", ("نام حساب", "نقش", "ماندهٔ آغاز (تومان)", "مطالبه یا تعدیل (تومان)",
                                 "واریز (تومان)", "ماندهٔ پایان (تومان)"),
               [(account_name(row), row["label"], tomans(row["opening_amount"]), tomans(row["due_amount"]),
                 tomans(row["received_amount"]), tomans(row["closing_amount"])) for row in accounts])
    movements = ("گردش اشخاص", ("حساب", "تاریخ شمسی", "رویداد", "مبلغ (تومان)", "مانده (تومان)"),
                 [(account_name(row), date_input(move["entry"].day), move["entry"].label,
                   tomans(move["entry"].amount), tomans(move["balance"]))
                  for row in accounts for move in row.get("movements", [])])
    return summary, movements


def debt_tables(accounts):
    debts, allocations = [], []
    for row in accounts:
        name = account_name(row)
        for debt in row["debts"]:
            entry = debt["entry"]
            identifying = (name, date_input(entry.day), entry.label)
            debts.append((*identifying, tomans(entry.amount), tomans(debt["remaining"])))
            for allocation in debt["allocations"]:
                credit = allocation["entry"]
                allocations.append((*identifying, date_input(credit.day), credit.label,
                                    credit.deposit_id, tomans(allocation["amount"])))
    debt_headers = ("حساب", "تاریخ بدهی", "ردیف بدهی")
    return (
        ("ریز بدهی‌ها", (*debt_headers, "مبلغ (تومان)", "مانده (تومان)"), debts),
        ("تخصیص‌ها", (*debt_headers, "تاریخ تخصیص", "رویداد", "شناسهٔ واریز", "مبلغ (تومان)"), allocations),
    )


def unit_tables(data):
    summary = ("خلاصه", ("ماندهٔ آغاز (تومان)", "مطالبه یا تعدیل (تومان)", "واریز (تومان)", "ماندهٔ پایان (تومان)"),
               [tuple(tomans(data[key]) for key in ("opening", "due", "received", "closing"))])
    movements = ("گردش واحد", ("تاریخ شمسی", "رویداد", "حساب", "پیگیری", "مبلغ (تومان)", "مانده (تومان)"),
                 [(date_input(row["date"]), row["label"], row.get("detail", ""), row.get("reference", ""),
                   tomans(row["amount"]), tomans(row["balance"])) for row in data["movements"]])
    shares = ("سهم فعلی هزینه‌ها", ("تاریخ پایان هزینه", "نوع هزینه", "مسئول پرداخت", "سهم (تومان)"),
              [(date_input(item["share"].bill.end), item["share"].bill.category_name,
                item["share"].responsible_person.name if item["share"].responsible_person else "طبق انتساب ماهانه",
                tomans(item["share"].amount)) for item in data["shares"]])
    methods = ("روش‌های تقسیم", ("تاریخ پایان هزینه", "نوع هزینه", "روش", "درصد", "ورودی", "سهم (تومان)"),
               [(date_input(item["share"].bill.end), item["share"].bill.category_name,
                 part["method"], part["percent"], part["basis"], tomans(part["amount"]))
                for item in data["shares"] for part in item["breakdown"]])
    return summary, movements, account_tables(data["accounts"])[0], shares, methods


def cash_tables(data):
    summary = ("خلاصهٔ صندوق", ("ماندهٔ آغاز (تومان)", "واریزی (تومان)", "پرداخت قبوض (تومان)",
                                "بازپرداخت (تومان)", "ماندهٔ پایان (تومان)"),
               [tuple(tomans(data[key]) for key in ("opening", "incoming", "outgoing", "reimbursed", "closing"))])
    movements = ("گردش صندوق", ("تاریخ شمسی", "رویداد", "پیگیری", "مبلغ (تومان)", "مانده (تومان)"),
                 [(date_input(row["date"]), row["label"], row["reference"], tomans(row["amount"]),
                   tomans(row["balance"])) for row in data["movements"]])
    return summary, movements


def expense_tables(data):
    def bill_rows(items):
        return [(date_input(row["bill"].end), row["category"], row["supplier"], tomans(row["amount"]),
                 tomans(row["paid"]), tomans(row["unpaid"])) for row in items]

    headers = ("تاریخ پایان هزینه", "نوع هزینه", "تأمین‌کننده", "مبلغ (تومان)", "پرداخت (تومان)", "باقی‌مانده (تومان)")
    return (
        ("جمع هزینه‌ها", ("نوع هزینه", "مبلغ (تومان)"),
         [(name, tomans(amount)) for name, amount in data["categories"]]),
        ("هزینه‌های بازه", headers, bill_rows(data["expenses"])),
        ("جمع بدهی تأمین‌کنندگان", ("تأمین‌کننده", "مانده (تومان)"),
         [(name, tomans(amount)) for name, amount in data["suppliers"]]),
        ("قبوض پرداخت‌نشده", headers, bill_rows(data["payables"])),
    )
