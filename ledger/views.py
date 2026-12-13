from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4
from django import forms
from django.core import signing
from django.db import transaction
from django.db.models import Q, Sum
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from .access import manager_only
from .dates import PersianDate, current_month, date_input, date_label, fa, following_month, money
from .forms import StartForm, UnitForm, EditOpening, ChargeForm, DepositForm, EditDeposit, UtilityBillForm, ResidenceForm, ReasonForm, AccountPersonForm, AllocationForm, CashOpeningForm, BillPaymentForm, BillReimbursementForm, ExpenseTypeForm, UnitAreaForm
from .models import Building, Unit, Charge, Deposit, Change, UtilityBill, BillShare, Residence, Settlement, SettlementLine, SettlementCorrection, AccountPerson, AccountAllocation, BillPayment, BillReimbursement, ExpenseType, ExpenseDraft, ExpenseRevision
from .allocation import METHODS
from .expense_history import ensure_baseline, record_revision, responsibility_snapshot
from .cash import bills_with_payments, cash_report, personal_payments
from .report import report, signed_money, statement
from .person_accounts import account_rows, obligations, split, suggested_days
from .settlements import actual_costs, record_bill_corrections


def selected_month(request, building):
    raw = request.GET.get("month")
    if raw is None:
        return max(building.start, current_month())
    try:
        month = PersianDate(month=True).clean(raw)
    except forms.ValidationError:
        raise Http404
    if month < building.start:
        raise Http404
    return month


def home(month):
    return reverse("dashboard") + "?month=" + date_input(month, True)


def form_page(request, title, form, **context):
    return render(request,"ledger/form.html",{"title":title,"form":form, **context})


@manager_only
def dashboard(request):
    building = Building.objects.filter(pk=1).first()
    if not building:
        return redirect("start")
    month = selected_month(request,building)
    charge, rows = report(month)
    deposits = Deposit.objects.filter(bank_date__gte=month,bank_date__lt=following_month(month))
    pending = deposits.filter(void=False, confirmed__isnull=True)
    total = pending.aggregate(s=Sum("amount"))["s"] or 0
    entries = pending if request.GET.get("pending") == "1" else deposits
    entries = entries.select_related("unit", "person").order_by("-bank_date","-id")
    return render(request,"ledger/dashboard.html",{"month":date_input(month,True), "month_title":date_label(month,True),
        "rows":rows, "charge":charge,
        "settled":Settlement.objects.filter(month=month).exists(),
        "corrections":SettlementCorrection.objects.filter(month=month).select_related(
            "line__unit", "line__settlement").order_by("pk"), "count":fa(pending.count()), "total":money(total),
        "bills":bills_with_payments().select_related("expense_type").order_by("-end", "utility").prefetch_related(
            "shares__unit", "shares__responsible_person"),
        "filtered":request.GET.get("pending")=="1", "entries":entries})


@manager_only
def summary(request, pk):
    month = selected_month(request,get_object_or_404(Building,pk=1))
    _, rows = report(month)
    for row in rows:
        if row["unit"].pk == pk:
            return JsonResponse({"text":statement(month,row,account_rows(row["unit"],month) if row["unit"].people.exists() else [])})
    raise Http404


@manager_only
@require_http_methods(["GET","POST"])
@transaction.atomic
def start(request):
    if Building.objects.filter(pk=1).exists():
        return redirect("dashboard")
    form = StartForm(request.POST or None, initial={"start":date_input(current_month(),True)})
    if request.method == "POST" and form.is_valid():
        month = form.cleaned_data["start"]
        Building.objects.create(pk=1,start=month)
        return redirect(home(month))
    return form_page(request,"شروع حساب‌های ساختمان", form)


@manager_only
@require_http_methods(["GET","POST"])
@transaction.atomic
def unit_form(request, pk=None):
    building = get_object_or_404(Building,pk=1)
    month = selected_month(request,building)
    unit = get_object_or_404(Unit,pk=pk) if pk else None
    initial = {}
    if unit:
        initial = {"amount":Decimal(abs(unit.opening))/10,
                   "state":"credit" if unit.opening<0 else "debt" if unit.opening else "settled"}
    form = (EditOpening if unit else UnitForm)(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        if unit:
            Change.objects.create(subject=f"unit:{unit.pk}",before={"opening":unit.opening},
                                  after={"opening":form.signed()},reason=form.cleaned_data["reason"])
            unit.opening = form.signed()
            unit.save()
            return redirect(home(month))
        number = form.cleaned_data["number"]
        if Unit.objects.filter(number=number).exists():
            form.add_error("number","این واحد قبلاً ثبت شده است.")
        else:
            Unit.objects.create(number=number,opening=form.signed())
            return redirect(home(month))
    return form_page(request, f"ماندهٔ اولیهٔ {unit}" if unit else "افزودن واحد", form, back=home(month),
                     note="مانده تا ابتدای " + date_label(building.start,True))


@manager_only
@require_http_methods(["GET","POST"])
@transaction.atomic
def charge_form(request):
    month = selected_month(request,get_object_or_404(Building,pk=1))
    if Settlement.objects.filter(month=month).exists():
        return redirect(home(month))
    previous = Charge.objects.filter(month__lte=month).order_by("-month").first()
    form = ChargeForm(request.POST or None, initial={"amount":Decimal(previous.amount)/10 if previous else None})
    if request.method == "POST" and form.is_valid():
        Charge.objects.update_or_create(month=month,defaults={"amount":int(form.cleaned_data["amount"]*10)})
        return redirect(home(month))
    return form_page(request,"شارژ " + date_label(month,True),form,back=home(month),
                     note="این مبلغ برای همهٔ واحدها اعمال می‌شود.")


def snapshot(deposit):
    return {"bank_date":deposit.bank_date.isoformat(), "amount":deposit.amount, "unit":deposit.unit_id,
            "reference":deposit.reference,"void":deposit.void,"person":deposit.person_id}


@manager_only
@require_http_methods(["GET","POST"])
@transaction.atomic
def deposit_form(request, pk=None):
    building = get_object_or_404(Building,pk=1)
    month = selected_month(request,building)
    deposit = get_object_or_404(Deposit,pk=pk) if pk else None
    initial = {"bank_date":date_input(timezone.localdate())}
    if deposit:
        initial = {**snapshot(deposit), "bank_date":date_input(deposit.bank_date),"version":deposit.version}
    form = (EditDeposit if deposit else DepositForm)(request.POST or None,initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        if not data["person"] and data["unit"]:
            if deposit and deposit.confirmed and deposit.unit_id == data["unit"].pk:
                data["person"] = deposit.person
            else:
                today = timezone.localdate()
                data["person"] = data["unit"].people.filter(role=AccountPerson.Role.RESIDENT, start__lte=today).filter(
                    Q(end__isnull=True) | Q(end__gt=today)
                ).order_by("-start", "-pk").first()
        if data["bank_date"] < building.start:
            form.add_error("bank_date","این تاریخ پیش از ماه شروع حساب‌هاست.")
        elif deposit and (deposit.void or data["version"] != deposit.version):
            form.add_error(None,"این ردیف تغییر کرده است. به گزارش بازگردید و دوباره آن را باز کنید.")
        elif deposit:
            before = snapshot(deposit)
            voiding = request.POST.get("action") == "void"
            if voiding:
                deposit.void = True
            else:
                for field in ("bank_date","amount","reference","unit","person"):
                    setattr(deposit,field,data[field])
            after = snapshot(deposit)
            changed = {k for k in before if before[k] != after[k]}
            matching = changed <= {"unit", "person"} and before["unit"] is None and deposit.unit_id
            if before["unit"] and not deposit.unit_id:
                form.add_error("unit","برای اصلاح، واحد مقصد را تعیین کنید.")
            elif changed and not matching and not data["reason"]:
                form.add_error("reason","دلیل تغییر را وارد کنید.")
            else:
                if not deposit.confirmed and deposit.unit_id:
                    deposit.confirmed = timezone.now()
                deposit.version += 1
                deposit.save()
                if changed:
                    Change.objects.create(subject=f"deposit:{pk}", before=before,after=after,
                                          reason=data["reason"] or "تطبیق رسید")
                return redirect(report_for(deposit))
        else:
            saved, _ = Deposit.objects.get_or_create(key=data["key"],defaults={
                "bank_date":data["bank_date"],"amount":data["amount"],"reference":data["reference"],
                "unit":data["unit"],"person":data["person"],"confirmed":timezone.now() if data["unit"] else None})
            return redirect(report_for(saved))
    return form_page(request,"بررسی واریز" if deposit else "ثبت واریز",form,back=home(month),
                     edit=bool(pk), note="پس از تطبیق رسید، واحد و حساب شخص را انتخاب کنید. پیش‌فرض برای واریز تازه، ساکن فعلی واحد است.")


def report_for(deposit):
    return reverse("dashboard") + "?month=" + date_input(deposit.bank_date,True)


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def bill_form(request, pk=None, draft_id=None):
    building = get_object_or_404(Building, pk=1)
    month = selected_month(request, building)
    units = list(Unit.objects.order_by("number"))
    bill = get_object_or_404(UtilityBill, pk=pk, voided_at__isnull=True) if pk is not None else None
    draft = get_object_or_404(ExpenseDraft, pk=draft_id) if draft_id else None
    if draft and draft.finalized_bill_id:
        return redirect(home(draft.finalized_bill.end))
    initial = {"participants": [unit.pk for unit in units], "method": "auto"}
    original = None
    if draft:
        initial = draft.values
    if bill:
        config = bill.allocation_config
        category = f"type:{bill.expense_type_id}" if bill.expense_type_id else bill.utility
        initial.update(utility=category, start=date_input(bill.start), end=date_input(bill.end), amount=bill.amount)
        initial["method"] = config.get("method", "auto")
        initial["participants"] = config.get("units", initial["participants"])
        initial.update({f"responsible_{unit_id}": person_id for unit_id, person_id in
                        bill.shares.values_list("unit_id", "responsible_person_id")})
        initial.update({f"percent_{method}": weight for method, weight in config.get("percentages", {}).items()})
        for part in config.get("details", []):
            if part["method"] in {"consumption", "manual"}:
                for unit in units:
                    initial[f"{part['method']}_{unit.pk}"] = part["basis"].get(str(unit.number))
        original = [bill.pk, bill.revisions.values_list("number", flat=True).first() or 0]

    post = request.POST if request.method == "POST" else None
    draft_revision = draft.updated_at.isoformat() if draft else ""
    draft_conflict = bool(draft and post is not None and post.get("draft_revision") != draft_revision)
    if draft_conflict:
        post = None
    form = UtilityBillForm(post, units=units, ledger_start=building.start, initial=initial,
                           existing=bill, allow_legacy=not draft)
    try:
        draft_key = UUID(post.get("draft_key", "")) if post is not None else uuid4()
    except ValueError:
        draft_key = uuid4()
    if post is not None and post.get("action") == "draft" and not bill:
        values = form.draft_values()
        if draft:
            draft.values = values
            draft.save(update_fields=["values", "updated_at"])
        else:
            draft, _ = ExpenseDraft.objects.get_or_create(pk=draft_key, defaults={"values": values})
        return redirect(reverse("bill_draft_edit", args=[draft.pk]) + "?month=" + date_input(month, True))

    preview, details, token = None, [], ""
    if post is not None and form.is_valid():
        data = form.cleaned_data
        config = data["config"]
        category = data["expense_type"]
        period = {"utility": "" if category else data["utility"], "start": data["start"], "end": data["end"],
                  "expense_type": category}
        selected = [unit for unit in units if unit.number in data["shares"]]
        preview = [{"unit": unit.number, "share": data["shares"][unit.number],
                    "weight": data["weights"].get(unit.number, 0),
                    "responsibility": responsibility_snapshot(data["responsible_people"][unit.pk])}
                   for unit in selected]
        details = [
            {**part, "label": METHODS[part["method"]],
             "rows": [{"unit": unit.number, "basis": part["basis"][str(unit.number)],
                       "share": part["shares"][str(unit.number)]} for unit in selected]}
            for part in config.get("details", [])
        ]
        snapshot = [data["utility"], data["start"].isoformat(), data["end"].isoformat(),
                    data["amount"], [unit.pk for unit in selected], preview, config, original,
                    [str(draft.pk), draft_revision] if draft else None]
        salt = "ledger.bill-preview"
        token = signing.dumps([snapshot, str(uuid4())], salt=salt)
        if request.POST.get("action") == "confirm":
            try:
                reviewed, submission_key = signing.loads(request.POST.get("preview_token", ""), salt=salt, max_age=1800)
            except (signing.BadSignature, ValueError):
                reviewed = None
            if reviewed != snapshot:
                form.add_error(None, "اطلاعات هزینه یا سهم‌ها تغییر کرده‌اند یا تأیید منقضی شده است. دوباره بررسی کنید.")
            elif category and bill is None and UtilityBill.objects.filter(submission_key=submission_key).exists():
                return redirect(home(data["end"]))
            elif not category and UtilityBill.objects.filter(**period, voided_at__isnull=True).exclude(pk=pk).exists():
                form.add_error(None, "قبضی از همین نوع برای این دوره قبلاً ثبت شده است.")
                preview = None
            elif bill and not data["reason"]:
                form.add_error("reason", "دلیل اصلاح هزینه را وارد کنید.")
            else:
                affected_dates = [bill.end] if bill else []
                values = {**period, "amount": data["amount"], "allocation_config": config}
                if bill:
                    ensure_baseline(bill)
                    for field, value in values.items():
                        setattr(bill, field, value)
                    bill.save(update_fields=list(values))
                else:
                    bill = UtilityBill.objects.create(**values, source="manual", submission_key=submission_key,
                                                      recorded_at=timezone.now())
                bill.shares.exclude(unit__in=selected).delete()
                BillShare.objects.bulk_create([
                    BillShare(bill=bill, unit=unit, amount=data["shares"][unit.number],
                              responsible_person=data["responsible_people"][unit.pk])
                    for unit in selected
                ], update_conflicts=True, unique_fields=["bill", "unit"],
                   update_fields=["amount", "responsible_person"])
                kind = ExpenseRevision.Kind.EDITED if pk is not None else ExpenseRevision.Kind.CREATED
                record_revision(bill, kind, data.get("reason", ""))
                record_bill_corrections([*affected_dates, bill.end], f"ثبت یا اصلاح هزینه {fa(bill.pk)}")
                if draft:
                    draft.finalized_bill = bill
                    draft.save(update_fields=["finalized_bill"])
                return redirect(home(data["end"]))
    return render(request, "ledger/bill_form.html", {
        "title": "اصلاح هزینه" if bill else "ادامهٔ پیش‌نویس هزینه" if draft else "ثبت هزینه یا قبض",
        "bill": bill, "draft": draft, "can_save_draft": bill is None, "draft_revision": draft_revision,
        "draft_key": draft_key, "draft_conflict": draft_conflict, "form": form, "back": home(month), "preview": preview, "preview_token": token,
        "details": details, "scale": form.cleaned_data["config"].get("scale") if preview else None,
        "water": preview and bool(form.cleaned_data["weights"]) and
                 (form.cleaned_data["utility"] == "water"
                  or "occupant_days" in form.cleaned_data["config"].get("percentages", {})),
        "month": date_input(month, True),
    })


@manager_only
def bill_drafts(request):
    month = selected_month(request, get_object_or_404(Building, pk=1))
    categories = dict(UtilityBill._meta.get_field("utility").choices)
    categories.update({f"type:{item.pk}": item.name for item in ExpenseType.objects.all()})
    rows = [{"draft": draft, "name": categories.get(draft.values.get("utility"), "نوع هزینه تعیین نشده"),
             "amount": draft.values.get("amount"), "start": draft.values.get("start"), "end": draft.values.get("end")}
            for draft in ExpenseDraft.objects.filter(finalized_bill__isnull=True).order_by("-updated_at", "pk")]
    return render(request, "ledger/bill_drafts.html", {
        "rows": rows, "back": home(month) + "#bill-history", "month": date_input(month, True),
    })


@manager_only
def bill_history(request, pk):
    month = selected_month(request, get_object_or_404(Building, pk=1))
    bill = get_object_or_404(UtilityBill, pk=pk)
    rows = []
    for revision in bill.revisions.all():
        snapshot = revision.snapshot
        config = snapshot["allocation"]
        details = [
            {**part, "label": METHODS.get(part["method"], part["method"]),
             "occupancies": [
                 {**item, "start": date_label(date.fromisoformat(item["start"])),
                  "end": date_label(date.fromisoformat(item["end"])) if item["end"] else ""}
                 for item in part.get("occupancies", [])
             ],
             "shares": [
                {"number": share["number"], "basis": part["basis"].get(str(share["number"])),
                 "amount": part["shares"].get(str(share["number"]))}
                for share in snapshot["shares"]
            ]}
            for part in config.get("details", [])
        ]
        rows.append({"revision": revision, "snapshot": snapshot, "details": details,
                     "start": date_label(date.fromisoformat(snapshot["start"])),
                     "end": date_label(date.fromisoformat(snapshot["end"]))})
    return render(request, "ledger/bill_history.html", {"bill": bill, "rows": rows,
                                                       "back": home(month) + "#bill-history"})


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def bill_void(request, pk):
    bill = get_object_or_404(UtilityBill, pk=pk)
    back = home(bill.end) + "#bill-history"
    if bill.voided_at:
        return redirect(back)
    form = ReasonForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        if request.POST.get("action") == "confirm":
            ensure_baseline(bill)
            bill.voided_at = timezone.now()
            bill.void_reason = form.cleaned_data["reason"]
            bill.save(update_fields=["voided_at", "void_reason"])
            record_revision(bill, ExpenseRevision.Kind.VOIDED, bill.void_reason)
            record_bill_corrections([bill.end], f"ابطال قبض {fa(bill.pk)}")
            return redirect(back)
        form.add_error(None, "برای ابطال، دکمهٔ تأیید ابطال را بزنید.")
    return render(request, "ledger/bill_void.html", {"bill": bill, "form": form, "back": back})


@manager_only
def residents(request):
    units = Unit.objects.order_by("number").prefetch_related("residences")
    return render(request, "ledger/residents.html", {"units": units})


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def residence_edit(request, unit_id, pk=None):
    unit = get_object_or_404(Unit, pk=unit_id)
    period = get_object_or_404(Residence, pk=pk, unit=unit) if pk else Residence(unit=unit)
    initial = {}
    if pk:
        initial = {"people": period.people, "start": date_input(period.start),
                   "end": date_input(period.end) if period.end else ""}
    form = ResidenceForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        start, end = data["start"], data["end"]
        overlaps = unit.residences.exclude(pk=pk).filter(Q(end__isnull=True) | Q(end__gt=start))
        if end:
            overlaps = overlaps.filter(start__lt=end)
        if end and end <= start:
            form.add_error("end", "تاریخ پایان باید بعد از تاریخ شروع باشد.")
        elif overlaps.exists():
            form.add_error(None, "این بازه با دورهٔ دیگری از همین واحد هم‌پوشانی دارد.")
        else:
            period.start, period.end, period.people = start, end, data["people"]
            period.save()
            return redirect("residents")
    return form_page(request, f"دورهٔ سکونت {unit}", form, back=reverse("residents"),
                     note="روز پایان در محاسبه نمی‌آید. برای تغییر سهم قبض نهایی، اصلاح هزینه را در سوابق قبوض ثبت کنید.")


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def settle_month(request):
    month = selected_month(request, get_object_or_404(Building, pk=1))
    if Settlement.objects.filter(month=month).exists():
        return redirect(home(month))
    charge = Charge.objects.filter(month=month).first()
    advance = charge.amount if charge else 0
    units = list(Unit.objects.order_by("number"))
    actual, person_amounts = actual_costs(month)
    snapshot = [month.isoformat(), advance, [[u.pk, actual[u.pk], person_amounts[u.pk]] for u in units]]
    salt = "ledger.settlement"
    error = ""
    if request.method == "POST" and units:
        try:
            reviewed = signing.loads(request.POST.get("preview_token", ""), salt=salt, max_age=1800)
        except signing.BadSignature:
            reviewed = None
        if reviewed == snapshot and request.POST.get("action") == "confirm":
            settlement = Settlement.objects.create(month=month)
            SettlementLine.objects.bulk_create([
                SettlementLine(settlement=settlement, unit=unit, advance=advance, actual=actual[unit.pk],
                               adjustment=actual[unit.pk] - advance, person_amounts=person_amounts[unit.pk])
                for unit in units
            ])
            return redirect(home(month))
        error = "اطلاعات تسویه تغییر کرده یا تأیید منقضی شده است. دوباره بررسی کنید."
    person_ids = {int(person_id) for amounts in person_amounts.values() for person_id in amounts}
    people = AccountPerson.objects.in_bulk(person_ids)
    return render(request, "ledger/settlement.html", {
        "back": home(month), "month_title": date_label(month, True), "error": error,
        "preview_token": signing.dumps(snapshot, salt=salt),
        "has_responsibility": bool(person_ids),
        "rows": [{"unit": unit, "advance": money(advance), "actual": money(actual[unit.pk]),
                  "adjustment": signed_money(actual[unit.pk] - advance),
                  "assigned": [(people[int(person_id)], money(amount))
                               for person_id, amount in person_amounts[unit.pk].items()]} for unit in units],
    })


@manager_only
def unit_accounts(request, pk):
    unit = get_object_or_404(Unit, pk=pk)
    month = selected_month(request, get_object_or_404(Building, pk=1))
    return render(request, "ledger/accounts.html", {
        "unit": unit, "people": unit.people.order_by("role", "-start"),
        "month": date_input(month, True), "month_title": date_label(month, True),
        "rows": account_rows(unit, month), "back": home(month),
    })


def accounts_url(unit, month):
    return reverse("unit_accounts", args=[unit.pk]) + "?month=" + date_input(month, True)


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def person_form(request, unit_id, pk=None):
    unit = get_object_or_404(Unit, pk=unit_id)
    month = selected_month(request, get_object_or_404(Building, pk=1))
    person = get_object_or_404(AccountPerson, unit=unit, pk=pk) if pk else AccountPerson(unit=unit)
    initial = {}
    if pk:
        initial = {"name": person.name, "phone": person.phone, "role": person.role,
                   "start": date_input(person.start), "end": date_input(person.end) if person.end else ""}
    form = AccountPersonForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        others = unit.people.exclude(pk=pk).filter(role=data["role"]).filter(
            Q(end__isnull=True) | Q(end__gt=data["start"]))
        if data["end"]:
            others = others.filter(start__lt=data["end"])
        if others.exists():
            form.add_error(None, "دورهٔ این شخص با دورهٔ دیگری از همین نقش در واحد هم‌پوشانی دارد.")
        else:
            for field, value in data.items():
                setattr(person, field, value)
            person.save()
            return redirect(accounts_url(unit, month))
    return form_page(request, "مشخصات شخص", form, back=accounts_url(unit, month))


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def allocate_accounts(request, pk, opening=False):
    unit = get_object_or_404(Unit, pk=pk)
    month = selected_month(request, get_object_or_404(Building, pk=1))
    period = None if opening else month
    people = list(unit.people.order_by("role", "name"))
    rules = AccountAllocation.objects.filter(person__unit=unit, month=period)
    if not opening and rules.filter(days__isnull=False).exists():
        return redirect(reverse("prorate_accounts", args=[unit.pk]) + "?month=" + date_input(month, True))
    before = {str(person): percent for person, percent in rules.values_list("person_id", "percent")}
    form = AllocationForm(request.POST if request.method == "POST" else None, people=people, initial=before)
    back = accounts_url(unit, month)
    if not people:
        return redirect(back)
    if request.method == "POST" and form.is_valid():
        after = {str(person.pk): form.cleaned_data[str(person.pk)] for person in people
                 if form.cleaned_data[str(person.pk)]}
        if after != before:
            rules.delete()
            AccountAllocation.objects.bulk_create([
                AccountAllocation(person_id=person, month=period, percent=percent)
                for person, percent in after.items()
            ])
            Change.objects.create(subject=f"account-allocation:{unit.pk}:{period or 'opening'}",
                                  before=before, after=after, reason=form.cleaned_data["reason"])
        return redirect(back)
    title = "انتساب ماندهٔ اولیه" if opening else f"انتساب هزینهٔ {date_label(month, True)}"
    return form_page(request, title, form, back=back,
                     note="درصدها برای مبلغ مشمول انتساب ماهانه یا ماندهٔ اولیه هستند. باقی‌مانده بدون انتساب می‌ماند.")


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def prorate_accounts(request, pk):
    unit = get_object_or_404(Unit, pk=pk)
    month = selected_month(request, get_object_or_404(Building, pk=1))
    back = accounts_url(unit, month)
    people = list(unit.people.order_by("role", "start", "pk"))
    if not people:
        return redirect(back)
    end = following_month(month)
    total_days = (end - month).days
    proposal = suggested_days(people, month, end)
    rules = AccountAllocation.objects.filter(person__unit=unit, month=month)
    before = {str(rule.person_id): {"days": rule.days, "percent": rule.percent} for rule in rules}
    saved_days = {key: rule["days"] for key, rule in before.items() if rule["days"] is not None}
    initial = saved_days or {str(person.pk): proposal.get(person.pk, 0) for person in people}
    form = AllocationForm(request.POST if request.method == "POST" else None, people=people,
                          initial=initial, total=total_days, daily=True)
    amount = sum(value - sum(assigned.values()) for _, posted, responsible, value, assigned in obligations(end, [unit])
                 if posted == month and responsible == month)
    weights = {int(key): value for key, value in initial.items()}
    token = ""
    if request.method == "POST" and form.is_valid():
        weights = {person.pk: form.cleaned_data[str(person.pk)] or 0 for person in people}
        snapshot = [unit.pk, month.isoformat(), amount, [[key, value] for key, value in weights.items()], before,
                    [[p.pk, proposal.get(p.pk, 0)] for p in people], form.cleaned_data["reason"]]
        salt = "ledger.daily-allocation"
        token = signing.dumps(snapshot, salt=salt)
        if request.POST.get("action") == "confirm":
            try:
                reviewed = signing.loads(request.POST.get("preview_token", ""), salt=salt, max_age=1800)
            except signing.BadSignature:
                reviewed = None
            if reviewed == snapshot:
                after = {str(person_id): {"days": days, "percent": 0} for person_id, days in weights.items()}
                if after != before:
                    rules.delete()
                    AccountAllocation.objects.bulk_create([
                        AccountAllocation(person_id=person_id, month=month, days=days, percent=0)
                        for person_id, days in weights.items()
                    ])
                    Change.objects.create(subject=f"account-allocation:{unit.pk}:{month}",
                                          before=before, after=after, reason=form.cleaned_data["reason"])
                return redirect(back)
            form.add_error(None, "اطلاعات تقسیم تغییر کرده است یا تأیید منقضی شده. مبلغ‌ها را دوباره بررسی کنید.")
    shares = split(amount, weights.items(), total_days)
    rows = [{"name": person, "suggested": fa(proposal.get(person.pk, 0)), "days": fa(weights.get(person.pk, 0)),
             "amount": signed_money(shares.get(person.pk, 0))} for person in people]
    if sum(weights.values()) < total_days:
        rows.append({"name": "بدون انتساب", "suggested": fa(total_days - sum(proposal.values())),
                     "days": fa(total_days - sum(weights.values())), "amount": signed_money(shares.get(None, 0))})
    return render(request, "ledger/proration.html", {
        "form": form, "back": back, "unit": unit, "month_title": date_label(month, True),
        "rows": rows, "amount": money(amount), "days": fa(total_days), "preview_token": token,
    })


def cash_url(month):
    return reverse("cash_dashboard") + "?month=" + date_input(month, True)


@manager_only
def cash_dashboard(request):
    building = get_object_or_404(Building, pk=1)
    month = selected_month(request, building)
    payables = list(personal_payments().filter(to_repay__gt=0).order_by("paid_on", "pk"))
    return render(request, "ledger/cash.html", {
        **cash_report(building, month), "month": date_input(month, True),
        "month_title": date_label(month, True), "back": home(month), "building": building,
        "payables": payables, "total_payables": sum(item.to_repay for item in payables),
    })


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def cash_opening(request):
    building = get_object_or_404(Building, pk=1)
    month = selected_month(request, building)
    back = cash_url(month)
    initial = {"amount": Decimal(building.cash_opening) / 10 if building.cash_opening is not None else None}
    form = CashOpeningForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        amount = int(form.cleaned_data["amount"] * 10)
        if building.cash_opening != amount:
            Change.objects.create(subject="cash-opening", before={"amount": building.cash_opening},
                                  after={"amount": amount}, reason="ثبت موجودی اولیهٔ صندوق")
            building.cash_opening = amount
            building.save(update_fields=["cash_opening"])
        return redirect(back)
    return form_page(request, "موجودی اولیهٔ صندوق", form, back=back,
                     note=f"موجودی صندوق در ابتدای {date_label(building.start, True)} را پیش از واریزها و پرداخت‌ها وارد کنید.")


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def bill_payments(request, pk):
    building = get_object_or_404(Building, pk=1)
    month = selected_month(request, building)
    bill = get_object_or_404(bills_with_payments(), pk=pk)
    can_pay = not bill.voided_at and bill.outstanding > 0
    form = BillPaymentForm(request.POST if request.method == "POST" else None, initial={
        "paid_on": date_input(timezone.localdate()), "amount": Decimal(bill.outstanding) / 10,
    })
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        existing = BillPayment.objects.filter(key=data["key"], bill=bill).first()
        if existing:
            return redirect(cash_url(existing.paid_on))
        if not can_pay:
            form.add_error(None, "این قبض ماندهٔ قابل پرداخت ندارد.")
        elif data["paid_on"] < building.start:
            form.add_error("paid_on", "تاریخ پرداخت باید در بازهٔ حساب‌های ساختمان باشد.")
        elif data["amount"] > bill.outstanding:
            form.add_error("amount", "مبلغ پرداخت از ماندهٔ پرداخت‌نشده بیشتر است.")
        elif BillPayment.objects.filter(key=data["key"]).exists():
            form.add_error(None, "این فرم قبلاً استفاده شده است. صفحه را تازه‌سازی کنید.")
        else:
            BillPayment.objects.create(bill=bill, **data)
            return redirect(cash_url(data["paid_on"]))
    return render(request, "ledger/bill_payments.html", {
        "bill": bill, "payments": bill.payments.select_related("owner").order_by("paid_on", "pk"),
        "month": date_input(month, True), "form": form, "can_pay": can_pay, "back": home(month) + "#bill-history",
    })


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def reimburse_bill(request, pk):
    building = get_object_or_404(Building, pk=1)
    month = selected_month(request, building)
    payment = get_object_or_404(personal_payments(), pk=pk)
    form = BillReimbursementForm(request.POST if request.method == "POST" else None, initial={
        "paid_on": date_input(timezone.localdate()), "amount": Decimal(payment.to_repay) / 10,
    })
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        existing = BillReimbursement.objects.filter(key=data["key"]).first()
        if existing and existing.payment_id == payment.pk:
            return redirect(cash_url(existing.paid_on))
        if existing:
            form.add_error(None, "این فرم قبلاً استفاده شده است. صفحه را تازه‌سازی کنید.")
        elif data["paid_on"] < payment.paid_on:
            form.add_error("paid_on", "تاریخ بازپرداخت باید در روز پرداخت شخصی یا پس از آن باشد.")
        elif data["amount"] > payment.to_repay:
            form.add_error("amount", "مبلغ بازپرداخت از ماندهٔ طلب بیشتر است.")
        else:
            BillReimbursement.objects.create(payment=payment, **data)
            return redirect(cash_url(data["paid_on"]))
    return render(request, "ledger/bill_reimbursement.html", {
        "payment": payment, "entries": payment.reimbursements.order_by("paid_on", "pk"),
        "form": form, "back": cash_url(month),
    })


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def expense_types(request):
    month = selected_month(request, get_object_or_404(Building, pk=1))
    form = ExpenseTypeForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        ExpenseType.objects.create(name=form.cleaned_data["name"])
        return redirect(reverse("expense_types") + "?month=" + date_input(month, True))
    return render(request, "ledger/expense_types.html", {
        "form": form, "types": ExpenseType.objects.order_by("name"),
        "month": date_input(month, True), "back": home(month),
    })


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def unit_area(request, pk):
    unit = get_object_or_404(Unit, pk=pk)
    month = selected_month(request, get_object_or_404(Building, pk=1))
    form = UnitAreaForm(request.POST if request.method == "POST" else None, initial={"area":unit.area})
    back = home(month)
    if request.method == "POST" and form.is_valid():
        unit.area = form.cleaned_data["area"]
        unit.save(update_fields=["area"])
        return redirect(back)
    return form_page(request, f"متراژ {unit}", form, back=back)
