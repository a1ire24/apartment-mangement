from datetime import timedelta
from fractions import Fraction

from django.db.models import Q
from .dates import fa
from .models import Residence


METHODS = {
    "equal": "مساوی",
    "area": "بر اساس متراژ",
    "people": "بر اساس تعداد نفرات",
    "occupant_days": "بر اساس نفرروز",
    "consumption": "بر اساس مصرف دستی",
    "manual": "مبلغ دستی",
}


def distribute(amount, weights):
    total = sum(weights.values())
    if not total:
        raise ValueError("مجموع وزن‌های روش انتخاب‌شده باید بیشتر از صفر باشد.")
    exact = {key: Fraction(amount) * Fraction(weight) / Fraction(total) for key, weight in weights.items()}
    rounded = {key: int(value) for key, value in exact.items()}
    remaining = amount - sum(rounded.values())
    for key in sorted(weights, key=lambda key: (rounded[key] - exact[key], key))[:remaining]:
        rounded[key] += 1
    return rounded


def occupancy_basis(numbers, start, end, *, days):
    weights = dict.fromkeys(numbers, 0)
    if start == end:
        end += timedelta(days=1)
    if not days:
        start = end - timedelta(days=1)
    periods = Residence.objects.filter(unit__number__in=numbers, start__lt=end).filter(
        Q(end__isnull=True) | Q(end__gt=start)
    ).select_related("unit")
    inputs = []
    for period in periods:
        duration = (min(end, period.end or end) - max(start, period.start)).days
        weights[period.unit.number] += period.people * duration
        inputs.append({"unit": period.unit.number, "people": period.people, "days": duration,
                       "start": period.start.isoformat(), "end": period.end.isoformat() if period.end else None})
    return weights, inputs


def allocate_expense(units, start, end, amount, percentages, consumption, manual, *, scale=None):
    numbers = [unit.number for unit in units]
    # New allocations round to whole tomans whenever the total supports it.
    if scale is None:
        scale = 10 if amount % 10 == 0 else 1
    component_amounts = distribute(amount // scale, percentages)
    shares = dict.fromkeys(numbers, 0)
    details = []
    for method, percent in percentages.items():
        budget = component_amounts[method] * scale
        occupancies = None
        if method == "manual":
            weights = manual
            if sum(manual.values()) != budget or any(value % scale for value in manual.values()):
                raise ValueError(
                    f"جمع مبلغ‌های دستی باید دقیقاً {fa(f'{budget:,}')} ریال باشد و دقت مجاز را رعایت کند."
                )
            allocated = manual
        else:
            if method == "equal":
                weights = dict.fromkeys(numbers, 1)
            elif method == "area":
                if any(unit.area is None or unit.area <= 0 for unit in units):
                    raise ValueError("متراژ همهٔ واحدهای مشمول را در بخش حساب واحدها ثبت کنید.")
                weights = {unit.number: unit.area for unit in units}
            elif method in {"people", "occupant_days"}:
                weights, occupancies = occupancy_basis(numbers, start, end, days=method == "occupant_days")
            else:
                weights = consumption
            if not sum(weights.values()):
                raise ValueError(f"مجموع مبنای تقسیم «{METHODS[method]}» باید بیشتر از صفر باشد.")
            allocated = {key: value * scale for key, value in distribute(budget // scale, weights).items()}

        for number, value in allocated.items():
            shares[number] += value
        detail = {
            "method": method, "percent": percent, "amount": budget,
            "basis": {str(number): str(weight) for number, weight in weights.items()},
            "shares": {str(number): value for number, value in allocated.items()},
        }
        if occupancies is not None:
            detail["occupancies"] = occupancies
        details.append(detail)
    return shares, details, scale
