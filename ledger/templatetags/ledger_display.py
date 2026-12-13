from django import template
from django.utils import timezone
from ledger.report import signed_money
from ledger.dates import date_label, money, fa

register = template.Library()
register.filter("tomans", money)
register.filter("signed_amount", signed_money)
register.filter("persian", fa)
register.filter("solar", date_label)

@register.filter
def confirmed_day(value):
    return date_label(timezone.localtime(value).date())
