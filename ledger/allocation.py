from django.db.models import Q
from .models import Residence


def allocate_bill(utility, start, end, amount, numbers, *, include_weights=False):
    if set(numbers) != {1, 2, 3, 4}:
        raise ValueError("برای تقسیم قبض ساختمان شورا، واحدهای ۱ تا ۴ باید تعریف شده باشند.")
    weights = dict.fromkeys(numbers, 1)
    if utility == "water":
        weights = dict.fromkeys(numbers, 0)
        periods = Residence.objects.filter(unit__number__in=numbers, start__lt=end).filter(
            Q(end__isnull=True) | Q(end__gt=start)
        ).select_related("unit")
        for period in periods:
            days = (min(end, period.end or end) - max(start, period.start)).days
            weights[period.unit.number] += period.people * days
    total = sum(weights.values())
    if not total:
        raise ValueError("در این دوره هیچ نفرروز سکونتی ثبت نشده است.")
    parts = {n: divmod(amount * weight, total) for n, weight in weights.items()}
    shares = {n: quotient for n, (quotient, _) in parts.items()}
    remaining = amount - sum(shares.values())
    for n in sorted(numbers, key=lambda n: (-parts[n][1], n))[:remaining]:
        shares[n] += 1
    return (shares, weights) if include_weights else shares
