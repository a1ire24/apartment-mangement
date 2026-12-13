from decimal import Decimal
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
from .forms import StartForm, UnitForm, EditOpening, ChargeForm, DepositForm, EditDeposit, UtilityBillForm, ResidenceForm
from .models import Building, Unit, Charge, Deposit, Change, UtilityBill, BillShare, Residence
from .allocation import allocate_bill
from .report import report, statement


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
    entries = entries.select_related("unit").order_by("-bank_date","-id")
    return render(request,"ledger/dashboard.html",{"month":date_input(month,True), "month_title":date_label(month,True),
        "rows":rows, "charge":charge, "count":fa(pending.count()), "total":money(total),
        "bills":UtilityBill.objects.order_by("-end", "utility").prefetch_related("shares__unit"),
        "filtered":request.GET.get("pending")=="1", "entries":entries})


@manager_only
def summary(request, pk):
    month = selected_month(request,get_object_or_404(Building,pk=1))
    _, rows = report(month)
    for row in rows:
        if row["unit"].pk == pk:
            return JsonResponse({"text":statement(month,row)})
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
    previous = Charge.objects.filter(month__lte=month).order_by("-month").first()
    form = ChargeForm(request.POST or None, initial={"amount":Decimal(previous.amount)/10 if previous else None})
    if request.method == "POST" and form.is_valid():
        Charge.objects.update_or_create(month=month,defaults={"amount":int(form.cleaned_data["amount"]*10)})
        return redirect(home(month))
    return form_page(request,"شارژ " + date_label(month,True),form,back=home(month),
                     note="این مبلغ برای همهٔ واحدها اعمال می‌شود.")


def snapshot(deposit):
    return {"bank_date":deposit.bank_date.isoformat(), "amount":deposit.amount, "unit":deposit.unit_id,
            "reference":deposit.reference,"void":deposit.void}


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
                for field in ("bank_date","amount","reference","unit"):
                    setattr(deposit,field,data[field])
            after = snapshot(deposit)
            changed = {k for k in before if before[k] != after[k]}
            matching = changed == {"unit"} and before["unit"] is None and deposit.unit_id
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
                "unit":data["unit"],"confirmed":timezone.now() if data["unit"] else None})
            return redirect(report_for(saved))
    return form_page(request,"بررسی واریز" if deposit else "ثبت واریز",form,back=home(month),
                     edit=bool(pk), note="پس از تطبیق رسید با گردش بانک، واحد را انتخاب کنید.")


def report_for(deposit):
    return reverse("dashboard") + "?month=" + date_input(deposit.bank_date,True)


@manager_only
@require_http_methods(["GET", "POST"])
@transaction.atomic
def bill_form(request, pk=None):
    building = get_object_or_404(Building, pk=1)
    month = selected_month(request, building)
    units = list(Unit.objects.order_by("number"))
    bill = get_object_or_404(UtilityBill, pk=pk) if pk is not None else None
    initial = {}
    original = None
    if bill:
        initial = {"utility": bill.utility, "start": date_input(bill.start),
                   "end": date_input(bill.end), "amount": bill.amount}
        original = [bill.pk, bill.utility, bill.start.isoformat(), bill.end.isoformat(), bill.amount]
    form = UtilityBillForm(request.POST if request.method == "POST" else None,
                           units=units, ledger_start=building.start, initial=initial)
    preview = None
    token = ""
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        period = {"utility": data["utility"], "start": data["start"], "end": data["end"]}
        preview = [{"unit": unit.number, "share": data["shares"][unit.number],
                    "weight": data["weights"][unit.number]} for unit in units]
        snapshot = [data["utility"], data["start"].isoformat(), data["end"].isoformat(),
                    data["amount"], preview, original]
        salt = "ledger.bill-preview"
        token = signing.dumps(snapshot, salt=salt)
        if request.POST.get("action") == "confirm":
            try:
                reviewed = signing.loads(request.POST.get("preview_token", ""), salt=salt, max_age=1800)
            except signing.BadSignature:
                reviewed = None
            if reviewed != snapshot:
                form.add_error(None, "اطلاعات قبض یا سهم‌ها تغییر کرده‌اند یا تأیید منقضی شده است. دوباره بررسی کنید.")
            elif UtilityBill.objects.filter(**period).exclude(pk=pk).exists():
                form.add_error(None, "قبضی از همین نوع برای این دوره قبلاً ثبت شده است.")
                preview = None
            else:
                if bill:
                    bill.utility, bill.start, bill.end = period["utility"], period["start"], period["end"]
                    bill.amount = data["amount"]
                    bill.save(update_fields=["utility", "start", "end", "amount"])
                else:
                    bill = UtilityBill.objects.create(**period, amount=data["amount"], source="manual")
                BillShare.objects.bulk_create([
                    BillShare(bill=bill, unit=unit, amount=data["shares"][unit.number]) for unit in units
                ], update_conflicts=True, unique_fields=["bill", "unit"], update_fields=["amount"])
                return redirect(home(data["end"]))
    return render(request, "ledger/bill_form.html", {
        "title": "اصلاح قبض" if pk is not None else "ثبت قبض جدید", "form": form, "back": home(month), "preview": preview, "preview_token": token,
        "water": preview and form.cleaned_data["utility"] == "water",
    })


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
            affected = Q(end__gt=start)
            if end:
                affected &= Q(start__lt=end)
            if pk:
                old = Q(end__gt=period.start)
                if period.end:
                    old &= Q(start__lt=period.end)
                affected |= old
            try:
                with transaction.atomic():
                    period.start, period.end, period.people = start, end, data["people"]
                    period.save()
                    for bill in UtilityBill.objects.filter(affected, utility="water"):
                        rows = list(bill.shares.select_related("unit"))
                        shares = allocate_bill("water", bill.start, bill.end, bill.amount,
                                               [row.unit.number for row in rows])
                        for row in rows:
                            row.amount = shares[row.unit.number]
                        BillShare.objects.bulk_update(rows, ["amount"])
            except ValueError as exc:
                form.add_error(None, str(exc))
            else:
                return redirect("residents")
    return form_page(request, f"دورهٔ سکونت {unit}", form, back=reverse("residents"),
                     note="روز پایان در محاسبه نمی‌آید. ذخیرهٔ تغییرات، سهم قبوض آب دوره‌های مرتبط را دوباره محاسبه می‌کند.")
