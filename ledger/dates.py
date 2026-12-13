import re
from datetime import timedelta
import jdatetime
from django import forms
from django.utils import timezone

MONTHS = "فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند".split()
DIGITS = str.maketrans("0123456789,.", "۰۱۲۳۴۵۶۷۸۹٬٫")


def fa(value):
    return str(value).translate(DIGITS)


def jalali(date):
    return jdatetime.date.fromgregorian(date=date)


def date_input(date, month=False):
    return jalali(date).strftime("%Y/%m" if month else "%Y/%m/%d")


def date_label(date, month=False):
    d = jalali(date)
    label = f"{MONTHS[d.month-1]} {fa(d.year)}"
    return label if month else f"{fa(d.day)} {label}"


def month_start(date):
    return jalali(date).replace(day=1).togregorian()


def following_month(start):
    return month_start(start + timedelta(days=32))


def current_month():
    return month_start(timezone.localdate())


class PersianDate(forms.CharField):
    def __init__(self, *, month=False, allow_month=False, **kwargs):
        self.month = month
        self.allow_month = allow_month
        super().__init__(**kwargs)
        self.widget.attrs.update({"dir": "ltr", "placeholder": "۱۴۰۵/۰۷" if month else "۱۴۰۵/۰۷/۲۸"})

    def clean(self, value):
        raw = super().clean(value).replace("-", "/")
        if not raw and not self.required:
            return None
        pattern = r"\d{4}/\d{1,2}"
        if self.allow_month:
            pattern += r"(?:/\d{1,2})?"
        elif not self.month:
            pattern += r"/\d{1,2}"
        try:
            if not re.fullmatch(pattern, raw):
                raise ValueError
            parts = list(map(int, raw.split("/")))
            if len(parts) == 2:
                parts.append(1)
            return jdatetime.date(*parts).togregorian()
        except (ValueError, OverflowError):
            raise forms.ValidationError("تاریخ شمسی معتبر وارد کنید.")


def money(rials):
    whole, fraction = divmod(abs(rials), 10)
    return fa(f"{whole:,}" + (f".{fraction}" if fraction else ""))


def balance(rials):
    if not rials:
        return "۰ تومان · تسویه"
    return money(rials) + (" تومان بدهکار" if rials > 0 else " تومان بستانکار")
