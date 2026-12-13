import uuid
from django.db import models


class Building(models.Model):
    start = models.DateField()


class Unit(models.Model):
    number = models.PositiveIntegerField(unique=True)
    opening = models.BigIntegerField(default=0)

    def __str__(self):
        from .dates import fa
        return f"واحد {fa(self.number)}"


class Charge(models.Model):
    month = models.DateField(unique=True)
    amount = models.PositiveBigIntegerField()


class Deposit(models.Model):
    key = models.UUIDField(default=uuid.uuid4, unique=True)
    bank_date = models.DateField(db_index=True)
    amount = models.PositiveBigIntegerField()
    reference = models.CharField(max_length=100, blank=True)
    unit = models.ForeignKey(Unit, null=True, on_delete=models.PROTECT)
    confirmed = models.DateTimeField(null=True)
    void = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)


class Change(models.Model):
    subject = models.CharField(max_length=100)
    before = models.JSONField()
    after = models.JSONField()
    reason = models.TextField()
    created = models.DateTimeField(auto_now_add=True)


class Challenge(models.Model):
    digest = models.CharField(max_length=128)
    issued = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)


class UtilityBill(models.Model):
    utility = models.CharField(max_length=16, choices=[
        ("water", "آب"), ("electricity", "برق"), ("gas", "گاز"),
    ])
    start = models.DateField()
    end = models.DateField(db_index=True)
    amount = models.PositiveBigIntegerField()
    source = models.CharField(max_length=240)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["utility", "start", "end"], name="unique_bill_period")]


class BillShare(models.Model):
    bill = models.ForeignKey(UtilityBill, on_delete=models.PROTECT, related_name="shares")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT)
    amount = models.PositiveBigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bill", "unit"], name="unique_bill_share")]


class Residence(models.Model):
    unit = models.ForeignKey(Unit, related_name="residences", on_delete=models.PROTECT)
    people = models.PositiveIntegerField()
    start = models.DateField()
    end = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["unit__number", "start"]
