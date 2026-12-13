import uuid
from django.db import models


class Building(models.Model):
    start = models.DateField()
    cash_opening = models.PositiveBigIntegerField(null=True, blank=True)


class Unit(models.Model):
    class Occupancy(models.TextChoices):
        OCCUPIED = "occupied", "دارای ساکن"
        VACANT = "vacant", "خالی"

    number = models.PositiveIntegerField(unique=True)
    opening = models.BigIntegerField(default=0)
    opening_note = models.CharField(max_length=500, blank=True)
    floor = models.SmallIntegerField(null=True, blank=True)
    occupancy = models.CharField(max_length=8, choices=Occupancy.choices, blank=True)
    area = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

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
    person = models.ForeignKey("AccountPerson", null=True, blank=True, on_delete=models.PROTECT)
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


class ExpenseType(models.Model):
    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name


class UtilityBill(models.Model):
    utility = models.CharField(max_length=16, choices=[
        ("water", "آب"), ("electricity", "برق"), ("gas", "گاز"),
    ])
    expense_type = models.ForeignKey(ExpenseType, null=True, blank=True, on_delete=models.PROTECT)
    allocation_config = models.JSONField(default=dict, blank=True)
    submission_key = models.UUIDField(null=True, unique=True)
    recorded_at = models.DateTimeField(null=True, editable=False)
    start = models.DateField()
    end = models.DateField(db_index=True)
    amount = models.PositiveBigIntegerField()
    source = models.CharField(max_length=240)
    supplier = models.CharField(max_length=160, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.TextField(blank=True)

    @property
    def category_name(self):
        return self.expense_type.name if self.expense_type_id else self.get_utility_display()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["utility", "start", "end"],
            condition=models.Q(voided_at__isnull=True, expense_type__isnull=True),
            name="unique_active_utility_period",
        )]


class ExpenseRevision(models.Model):
    class Kind(models.TextChoices):
        BASELINE = "baseline", "سابقهٔ اولیه"
        CREATED = "created", "ثبت نهایی"
        EDITED = "edited", "اصلاح هزینه"
        VOIDED = "voided", "ابطال هزینه"

    bill = models.ForeignKey(UtilityBill, on_delete=models.PROTECT, related_name="revisions")
    number = models.PositiveIntegerField()
    kind = models.CharField(max_length=8, choices=Kind.choices)
    reason = models.TextField(blank=True)
    recorded_at = models.DateTimeField(null=True)
    snapshot = models.JSONField()

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["bill", "number"], name="unique_expense_revision"),
            models.CheckConstraint(
                condition=~models.Q(kind__in=["edited", "voided"], reason=""),
                name="expense_revision_has_reason",
            ),
        ]


class ExpenseDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    values = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    finalized_bill = models.OneToOneField(UtilityBill, null=True, blank=True, on_delete=models.PROTECT)


class BillShare(models.Model):
    bill = models.ForeignKey(UtilityBill, on_delete=models.PROTECT, related_name="shares")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT)
    amount = models.PositiveBigIntegerField()
    responsible_person = models.ForeignKey("AccountPerson", null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bill", "unit"], name="unique_bill_share")]


class Residence(models.Model):
    unit = models.ForeignKey(Unit, related_name="residences", on_delete=models.PROTECT)
    people = models.PositiveIntegerField()
    start = models.DateField()
    end = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["unit__number", "start"]


class Settlement(models.Model):
    month = models.DateField(unique=True)
    created = models.DateTimeField(auto_now_add=True)


class SettlementLine(models.Model):
    settlement = models.ForeignKey(Settlement, on_delete=models.PROTECT, related_name="lines")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT)
    advance = models.PositiveBigIntegerField()
    actual = models.PositiveBigIntegerField()
    adjustment = models.BigIntegerField()
    person_amounts = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["settlement", "unit"], name="unique_settlement_unit")]


class SettlementCorrection(models.Model):
    line = models.ForeignKey(SettlementLine, on_delete=models.PROTECT, related_name="corrections")
    month = models.DateField(db_index=True)
    amount = models.BigIntegerField()
    person_amounts = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=180)
    created = models.DateTimeField(auto_now_add=True)


class AccountPerson(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "مالک"
        RESIDENT = "resident", "ساکن"

    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="people")
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=30, blank=True)
    role = models.CharField(max_length=8, choices=Role.choices)
    start = models.DateField()
    end = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.unit} · {self.name} ({self.get_role_display()})"


class AccountAllocation(models.Model):
    person = models.ForeignKey(AccountPerson, on_delete=models.PROTECT, related_name="allocations")
    # Null identifies the initial balance, rather than a monthly obligation.
    month = models.DateField(null=True, blank=True)
    percent = models.PositiveSmallIntegerField()
    days = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["person", "month"], name="unique_account_month_allocation"),
            models.UniqueConstraint(fields=["person"], condition=models.Q(month__isnull=True),
                                    name="unique_account_opening_allocation"),
        ]


class BillPayment(models.Model):
    class Source(models.TextChoices):
        CASH = "cash", "صندوق ساختمان"
        MANAGER = "manager", "از جیب مدیر"
        OWNER = "owner", "از جیب مالک"

    key = models.UUIDField(default=uuid.uuid4, unique=True)
    bill = models.ForeignKey(UtilityBill, on_delete=models.PROTECT, related_name="payments")
    source = models.CharField(max_length=8, choices=Source.choices, default=Source.CASH)
    owner = models.ForeignKey(AccountPerson, null=True, blank=True, on_delete=models.PROTECT)
    paid_on = models.DateField(db_index=True)
    amount = models.PositiveBigIntegerField()
    reference = models.CharField(max_length=100, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    @property
    def payer(self):
        return self.owner.name if self.owner_id else "مدیر ساختمان"

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="bill_payment_positive"),
            models.CheckConstraint(
                condition=models.Q(source="owner", owner__isnull=False)
                | models.Q(source__in=["cash", "manager"], owner__isnull=True),
                name="bill_payment_source_owner",
            ),
        ]


class BillReimbursement(models.Model):
    key = models.UUIDField(default=uuid.uuid4, unique=True)
    payment = models.ForeignKey(BillPayment, on_delete=models.PROTECT, related_name="reimbursements")
    paid_on = models.DateField(db_index=True)
    amount = models.PositiveBigIntegerField()
    reference = models.CharField(max_length=100, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="bill_reimbursement_positive")]
