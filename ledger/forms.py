import uuid
from datetime import date
from decimal import Decimal
from django import forms
from .allocation import METHODS, allocate_expense
from .dates import PersianDate, date_label
from .models import Unit, UtilityBill, AccountPerson, BillPayment, ExpenseType


class Tomans(forms.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(min_value=0, max_digits=16, decimal_places=1,
                         widget=forms.TextInput(attrs={"inputmode": "decimal"}), **kwargs)

    def to_python(self, value):
        if isinstance(value, str):
            value = value.replace("٫", ".").replace("٬", "").replace(",", "")
        return super().to_python(value)


class StartForm(forms.Form):
    start = PersianDate(label="تاریخ شروع حساب‌ها", allow_month=True)


class ReportRangeForm(forms.Form):
    from_date = PersianDate(label="از تاریخ")
    to_date = PersianDate(label="تا تاریخ")

    def __init__(self, *args, ledger_start, **kwargs):
        self.ledger_start = ledger_start
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        first, last = data.get("from_date"), data.get("to_date")
        if first and first < self.ledger_start:
            self.add_error("from_date", f"گزارش از {date_label(self.ledger_start)} در دسترس است.")
        if last == date.max or (first and last and last < first):
            self.add_error("to_date", "تاریخ پایان معتبر و برابر یا بعد از تاریخ شروع وارد کنید.")
        return data


class OpeningForm(forms.Form):
    state = forms.ChoiceField(label="وضعیت اول دوره", choices=[("settled","تسویه"),("debt","بدهکار"),("credit","بستانکار")])
    amount = Tomans(label="ماندهٔ اولیه (تومان)", initial=0)
    opening_note = forms.CharField(label="توضیح ماندهٔ اولیه", max_length=500, required=False,
                                   widget=forms.Textarea(attrs={"rows": 2}))
    floor = forms.IntegerField(label="طبقه", min_value=-32768, max_value=32767, required=False)
    occupancy = forms.ChoiceField(label="وضعیت سکونت", choices=[("", "ثبت نشده"), *Unit.Occupancy.choices],
                                  required=False)

    def clean(self):
        data = super().clean()
        if "amount" in data and data.get("state") == "settled" and data["amount"]:
            self.add_error("amount", "برای حساب تسویه مبلغ صفر وارد کنید.")
        return data

    def signed(self):
        return int(self.cleaned_data["amount"] * 10) * (-1 if self.cleaned_data["state"] == "credit" else 1)


class UnitForm(OpeningForm):
    number = forms.IntegerField(label="شمارهٔ واحد", min_value=1, max_value=999999)
    field_order = ["number", "floor", "occupancy", "state", "amount", "opening_note"]


class ReasonForm(forms.Form):
    reason = forms.CharField(label="دلیل اصلاح یا ابطال", max_length=500)


class EditOpening(OpeningForm):
    reason = forms.CharField(label="دلیل اصلاح ماندهٔ اولیه", max_length=500, required=False)

    def __init__(self, *args, unit, **kwargs):
        self.unit = unit
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        for field in ("opening_note", "floor", "occupancy"):
            if field not in self.data:
                data[field] = getattr(self.unit, field)
        if not self.errors and (self.signed(), data["opening_note"]) != (self.unit.opening, self.unit.opening_note):
            if not data["reason"]:
                self.add_error("reason", "دلیل اصلاح ماندهٔ اولیه را وارد کنید.")
        return data


class ChargeForm(forms.Form):
    amount = Tomans(label="شارژ هر واحد (تومان)")


class DepositFields(forms.Form):
    bank_date = PersianDate(label="تاریخ بانکی")
    amount = forms.RegexField(label="مبلغ واریز (ریال)", regex=r"^[\d٬,]+$", max_length=23,
                              widget=forms.TextInput(attrs={"inputmode":"numeric"}))
    reference = forms.CharField(label="شمارهٔ پیگیری (اختیاری)", required=False, max_length=100)
    unit = forms.ModelChoiceField(label="واحد پس از تطبیق رسید", queryset=Unit.objects.order_by("number"),
                                  required=False, empty_label="در انتظار شناسایی")

    person = forms.ModelChoiceField(label="حساب شخص", required=False,
                                    queryset=AccountPerson.objects.select_related("unit").order_by("unit__number", "name"),
                                    empty_label="پیش‌فرض")

    def clean(self):
        data = super().clean()
        person = data.get("person")
        if person and person.unit != data.get("unit"):
            self.add_error("person", "شخص انتخاب‌شده باید متعلق به همین واحد باشد.")
        return data

    def clean_amount(self):
        raw = self.cleaned_data["amount"].replace("٬","").replace(",","")
        if not raw or len(raw)>16 or int(raw)<1:
            raise forms.ValidationError("مبلغ مثبت و معتبر وارد کنید.")
        return int(raw)


class DepositForm(DepositFields):
    key = forms.UUIDField(initial=uuid.uuid4, widget=forms.HiddenInput)


class EditDeposit(DepositFields):
    version = forms.IntegerField(widget=forms.HiddenInput)
    reason = forms.CharField(label="دلیل تغییر (برای اصلاح یا ابطال)", required=False, max_length=500)


class BillRials(forms.RegexField):
    def __init__(self, **kwargs):
        super().__init__(regex=r"^(?:\d+|\d{1,3}(?:[٬,]\d{3})+)$", max_length=23,
                         widget=forms.TextInput(attrs={"inputmode": "numeric"}), **kwargs)

    def clean(self, value):
        digits = super().clean(value).replace(",", "").replace("٬", "")
        if not digits:
            return None
        if len(digits) > 16:
            raise forms.ValidationError("حداکثر ۱۶ رقم وارد کنید.")
        return int(digits)


class UtilityBillForm(forms.Form):
    utility = forms.ChoiceField(label="نوع هزینه")
    start = PersianDate(label="شروع دوره")
    end = PersianDate(label="پایان دوره")
    amount = BillRials(label="مبلغ کل (ریال)")
    supplier = forms.CharField(label="تأمین‌کننده", max_length=160, required=False)
    participants = forms.ModelMultipleChoiceField(
        label="واحدهای مشمول", queryset=Unit.objects.order_by("number"),
        widget=forms.CheckboxSelectMultiple, required=False,
    )
    method = forms.ChoiceField(label="روش تقسیم", choices=[
        ("auto", "پیش‌فرض نوع هزینه"), *METHODS.items(), ("mixed", "ترکیب درصدی"),
    ], required=False)

    def __init__(self, *args, units, ledger_start, existing=None, allow_legacy=True, **kwargs):
        self.units = units
        self.ledger_start = ledger_start
        self.existing = existing
        self.allow_legacy = allow_legacy
        self.expense_types = {f"type:{item.pk}": item for item in ExpenseType.objects.order_by("name")}
        super().__init__(*args, **kwargs)
        self.fields["utility"].choices = [
            *UtilityBill._meta.get_field("utility").choices,
            *((key, item.name) for key, item in self.expense_types.items()),
        ]
        if existing:
            self.fields["reason"] = forms.CharField(label="دلیل اصلاح هزینه", max_length=500, required=False)
        for method, label in METHODS.items():
            self.fields[f"percent_{method}"] = forms.IntegerField(label=f"{label} (درصد)", min_value=0,
                                                                 max_value=100, required=False)
        self.people = {}
        people_by_unit = {unit.pk: [] for unit in units}
        for person in AccountPerson.objects.filter(unit__in=units).order_by("role", "-start", "pk"):
            self.people[str(person.pk)] = person
            start = date_label(person.start)
            end = date_label(person.end) if person.end else "ادامه دارد"
            people_by_unit[person.unit_id].append(
                (str(person.pk), f"{person.name} ({person.get_role_display()}) · {start} تا {end}")
            )
        for unit in units:
            self.fields[f"responsible_{unit.pk}"] = forms.ChoiceField(
                label=f"مسئول پرداخت {unit}", required=False,
                choices=[("", "طبق انتساب ماهانه"), *people_by_unit[unit.pk]],
                widget=forms.Select(attrs={"data-unit": unit.pk}),
            )
            self.fields[f"consumption_{unit.pk}"] = forms.DecimalField(
                label=f"مصرف {unit}", min_value=0, max_digits=12, decimal_places=3, required=False,
            )
            self.fields[f"manual_{unit.pk}"] = BillRials(label=f"سهم دستی {unit} (ریال)", required=False)

    def draft_values(self):
        values = {name: self.data.get(name, "") for name in self.fields if name != "participants"}
        selected = set(self.data.getlist("participants"))
        values["participants"] = [str(unit.pk) for unit in self.units if str(unit.pk) in selected]
        return values

    @property
    def main_fields(self):
        return [self[name] for name in ("utility", "start", "end", "amount", "supplier", "participants", "method")]

    @property
    def percentage_fields(self):
        return [self[f"percent_{method}"] for method in METHODS]

    @property
    def consumption_fields(self):
        return [self[f"consumption_{unit.pk}"] for unit in self.units]

    @property
    def manual_fields(self):
        return [self[f"manual_{unit.pk}"] for unit in self.units]

    @property
    def responsibility_fields(self):
        return [self[f"responsible_{unit.pk}"] for unit in self.units]

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        data["expense_type"] = self.expense_types.get(data["utility"])
        supplier = self.existing.supplier if self.existing and "supplier" not in self.data else data["supplier"]
        data["supplier"] = " ".join(supplier.split())
        if data["end"] < data["start"] or data["end"] < self.ledger_start:
            self.add_error("end", "پایان دوره باید در بازهٔ حساب‌های ساختمان و در روز شروع یا بعد از آن باشد.")
        if data["amount"] == 0:
            self.add_error("amount", "مبلغ هزینه باید بیشتر از صفر باشد.")
        if self.errors:
            return data

        method = data["method"]
        legacy = self.allow_legacy and not method and not data["expense_type"]
        if legacy:
            method = "auto"
        units = self.units if legacy else list(data["participants"])
        if not units:
            self.add_error("participants", "دست‌کم یک واحد مشمول را انتخاب کنید.")
        if not method:
            self.add_error("method", "روش تقسیم را انتخاب کنید.")
        if not legacy and data["amount"] % 10 and (not self.existing or self.existing.amount % 10 == 0):
            self.add_error("amount", "مبلغ هزینه باید معادل تومان صحیح باشد.")
        if self.errors:
            return data
        if method == "auto":
            if data["expense_type"]:
                self.add_error("method", "برای نوع هزینهٔ سفارشی، روش تقسیم را مشخص کنید.")
                return data
            percentages = {"occupant_days" if data["utility"] == "water" else "equal": 100}
        elif method == "mixed":
            percentages = {key: data[f"percent_{key}"] for key in METHODS if data[f"percent_{key}"]}
            if sum(percentages.values()) != 100:
                self.add_error(None, "مجموع درصدهای روش‌های تقسیم باید ۱۰۰ باشد.")
                return data
        else:
            percentages = {method: 100}

        values = {}
        for key in ("consumption", "manual"):
            values[key] = {unit.number: data[f"{key}_{unit.pk}"] for unit in units}
            if key in percentages:
                for unit in units:
                    if values[key][unit.number] is None:
                        self.add_error(f"{key}_{unit.pk}", "برای واحد مشمول مبلغ یا مقدار را وارد کنید. مقدار صفر مجاز است.")
        if self.errors:
            return data
        try:
            data["shares"], details, scale = allocate_expense(
                units, data["start"], data["end"], data["amount"], percentages,
                values["consumption"], values["manual"], scale=1 if legacy else None,
            )
        except ValueError as exc:
            self.add_error(None, str(exc))
            return data
        occupant_basis = next((part["basis"] for part in details if part["method"] == "occupant_days"), {})
        data["responsible_people"] = {unit.pk: self.people.get(data[f"responsible_{unit.pk}"]) for unit in units}
        data["weights"] = {int(number): int(days) for number, days in occupant_basis.items()}
        data["config"] = {"method": method, "percentages": percentages, "units": [unit.pk for unit in units],
                          "details": details, "scale": scale, "algorithm": "largest-remainder-v1"}
        return data


class ExpenseTypeForm(forms.Form):
    name = forms.CharField(label="نام نوع هزینه", max_length=100)

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if name in dict(UtilityBill._meta.get_field("utility").choices).values() or ExpenseType.objects.filter(name__iexact=name).exists():
            raise forms.ValidationError("این نوع هزینه از قبل وجود دارد.")
        return name


class UnitAreaForm(forms.Form):
    area = forms.DecimalField(label="متراژ (متر مربع)", min_value=Decimal("0.01"),
                              max_digits=10, decimal_places=2, required=False)


class ResidenceForm(forms.Form):
    people = forms.IntegerField(label="تعداد نفرات", min_value=1, max_value=9999)
    start = PersianDate(label="شروع سکونت")
    end = PersianDate(label="پایان سکونت (برای سکونت جاری خالی بگذارید)", required=False)


class AccountPersonForm(forms.Form):
    name = forms.CharField(label="نام", max_length=120)
    phone = forms.CharField(label="شمارهٔ تماس (اختیاری)", max_length=30, required=False)
    role = forms.ChoiceField(label="نقش", choices=AccountPerson.Role.choices)
    start = PersianDate(label="تاریخ شروع")
    end = PersianDate(label="تاریخ پایان (اختیاری)", required=False)

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["end"] <= data["start"]:
            self.add_error("end", "تاریخ پایان باید بعد از تاریخ شروع باشد.")
        return data


class AllocationForm(forms.Form):
    reason = forms.CharField(label="دلیل انتساب یا اصلاح آن", max_length=500)

    def __init__(self, *args, people, total=100, daily=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.people = people
        self.total = total
        self.daily = daily
        for person in people:
            self.fields[str(person.pk)] = forms.IntegerField(
                label=f"{'روزهای سهم' if daily else 'درصد سهم'} {person}", min_value=0, max_value=total, required=False,
            )
        self.field_order = [str(person.pk) for person in people] + ["reason"]

    def clean(self):
        data = super().clean()
        if sum(data.get(str(p.pk)) or 0 for p in self.people) > self.total:
            raise forms.ValidationError("جمع روزهای سهم نمی‌تواند از تعداد روزهای ماه بیشتر باشد." if self.daily
                                        else "جمع درصدها نمی‌تواند از ۱۰۰ بیشتر باشد.")
        return data


class CashOpeningForm(forms.Form):
    amount = Tomans(label="موجودی اولیهٔ صندوق (تومان)")


class BillReimbursementForm(forms.Form):
    key = forms.UUIDField(initial=uuid.uuid4, widget=forms.HiddenInput)
    paid_on = PersianDate(label="تاریخ پرداخت")
    amount = Tomans(label="مبلغ پرداخت (تومان)")
    reference = forms.CharField(label="شمارهٔ پیگیری (اختیاری)", required=False, max_length=100)

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("مبلغ پرداخت باید بیشتر از صفر باشد.")
        return int(amount * 10)


class BillPaymentForm(BillReimbursementForm):
    source = forms.ChoiceField(label="منبع پرداخت", choices=BillPayment.Source.choices,
                               initial=BillPayment.Source.CASH, required=False)
    owner = forms.ModelChoiceField(label="مالک پرداخت‌کننده (برای پرداخت از جیب مالک)",
                                   queryset=AccountPerson.objects.filter(role=AccountPerson.Role.OWNER)
                                   .select_related("unit").order_by("unit__number", "name"), required=False)
    field_order = ["source", "owner", "paid_on", "amount", "reference"]

    def clean(self):
        data = super().clean()
        source = data.get("source") or BillPayment.Source.CASH
        owner = data.get("owner")
        if source == BillPayment.Source.OWNER and not owner:
            self.add_error("owner", "مالک پرداخت‌کننده را انتخاب کنید.")
        elif source != BillPayment.Source.OWNER and owner:
            self.add_error("owner", "فقط برای پرداخت از جیب مالک، نام مالک را انتخاب کنید.")
        data["source"] = source
        return data
