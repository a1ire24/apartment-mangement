import uuid
from django import forms
from .allocation import allocate_bill
from .dates import PersianDate
from .models import Unit, UtilityBill


class Tomans(forms.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(min_value=0, max_digits=16, decimal_places=1,
                         widget=forms.TextInput(attrs={"inputmode": "decimal"}), **kwargs)

    def to_python(self, value):
        if isinstance(value, str):
            value = value.replace("٫", ".").replace("٬", "").replace(",", "")
        return super().to_python(value)


class StartForm(forms.Form):
    start = PersianDate(month=True, label="ماه شروع حساب‌ها")


class OpeningForm(forms.Form):
    state = forms.ChoiceField(label="وضعیت اول دوره", choices=[("settled","تسویه"),("debt","بدهکار"),("credit","بستانکار")])
    amount = Tomans(label="ماندهٔ اولیه (تومان)", initial=0)

    def clean(self):
        data = super().clean()
        if "amount" in data and data.get("state") == "settled" and data["amount"]:
            self.add_error("amount", "برای حساب تسویه مبلغ صفر وارد کنید.")
        return data

    def signed(self):
        return int(self.cleaned_data["amount"] * 10) * (-1 if self.cleaned_data["state"] == "credit" else 1)


class UnitForm(OpeningForm):
    number = forms.IntegerField(label="شمارهٔ واحد", min_value=1, max_value=999999)
    field_order = ["number", "state", "amount"]


class ReasonForm(forms.Form):
    reason = forms.CharField(label="دلیل اصلاح یا ابطال", max_length=500)


class EditOpening(OpeningForm, ReasonForm):
    pass


class ChargeForm(forms.Form):
    amount = Tomans(label="شارژ هر واحد (تومان)")


class DepositFields(forms.Form):
    bank_date = PersianDate(label="تاریخ بانکی")
    amount = forms.RegexField(label="مبلغ واریز (ریال)", regex=r"^[\d٬,]+$", max_length=23,
                              widget=forms.TextInput(attrs={"inputmode":"numeric"}))
    reference = forms.CharField(label="شمارهٔ پیگیری (اختیاری)", required=False, max_length=100)
    unit = forms.ModelChoiceField(label="واحد پس از تطبیق رسید", queryset=Unit.objects.order_by("number"),
                                  required=False, empty_label="در انتظار شناسایی")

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
        if len(digits) > 16:
            raise forms.ValidationError("حداکثر ۱۶ رقم وارد کنید.")
        return int(digits)


class UtilityBillForm(forms.Form):
    utility = forms.ChoiceField(label="نوع قبض", choices=UtilityBill._meta.get_field("utility").choices)
    start = PersianDate(label="شروع دوره")
    end = PersianDate(label="پایان دوره")
    amount = BillRials(label="مبلغ کل قبض (ریال)")

    def __init__(self, *args, units, ledger_start, **kwargs):
        super().__init__(*args, **kwargs)
        self.units = units
        self.ledger_start = ledger_start

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        if data["end"] <= data["start"] or data["end"] < self.ledger_start:
            self.add_error("end", "پایان دوره باید در بازهٔ حساب‌های ساختمان و بعد از شروع دوره باشد.")
        if data["amount"] == 0:
            self.add_error("amount", "مبلغ قبض باید بیشتر از صفر باشد.")
        if not self.errors:
            try:
                data["shares"], data["weights"] = allocate_bill(data["utility"], data["start"], data["end"],
                                               data["amount"], [u.number for u in self.units], include_weights=True)
            except ValueError as exc:
                self.add_error(None, str(exc))
        return data


class ResidenceForm(forms.Form):
    people = forms.IntegerField(label="تعداد نفرات", min_value=1, max_value=9999)
    start = PersianDate(label="شروع سکونت")
    end = PersianDate(label="پایان سکونت (برای سکونت جاری خالی بگذارید)", required=False)
