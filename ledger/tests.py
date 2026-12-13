from datetime import datetime
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo
import jdatetime
from django.test import TestCase, override_settings
from django.urls import reverse
from .models import Change, Deposit, Unit

MEHR = "?month=1405/07"
ABAN = "?month=1405/08"
PHONE = "09120000000"


@override_settings(MANAGER_PHONE=PHONE)
class LedgerTest(TestCase):
    def sign_in(self):
        with patch("ledger.access.send_code") as gateway:
            self.client.post("/login/", {"phone": PHONE})
            phone, code = gateway.call_args.args
            self.assertEqual(phone, PHONE)
            self.assertRedirects(self.client.post("/login/", {"action":"verify","code":code}),
                                 "/", fetch_redirect_response=False)
        return code

    def setUp(self):
        self.sign_in()
        self.client.post("/start/", {"start":"۱۴۰۵/۰۷"})
        self.client.post("/units/add/"+MEHR, {"number":"۴","amount":"۲۰۰۰۰۰","state":"debt"})
        self.unit = Unit.objects.get(number=4)
        self.client.post("/charge/"+MEHR, {"amount":"۵۰۰۰۰۰"})

    def add_deposit(self, **overrides):
        payload = {"key":str(uuid4()), "bank_date":"۱۴۰۵/۰۷/۲۸","amount":"۸٬۰۰۰٬۰۰۰"}
        payload.update(overrides)
        self.assertEqual(self.client.post("/deposits/add/"+MEHR, payload).status_code,302)
        return Deposit.objects.get(key=payload["key"])

    def update_deposit(self, deposit, **changes):
        deposit.refresh_from_db()
        data = {"version":deposit.version, "bank_date":"1405/07/28","amount":deposit.amount,
                "reference":deposit.reference,"unit":self.unit.pk}
        data.update(changes)
        return self.client.post(reverse("deposit_edit",args=[deposit.pk])+MEHR,data)

    def test_unit_four(self):
        deposit = self.add_deposit()
        pending = self.client.get("/"+MEHR+"&pending=1")
        self.assertContains(pending, "۷۰۰٬۰۰۰ تومان بدهکار")
        self.assertEqual((pending.context["count"],pending.context["total"]),("۱","۸۰۰٬۰۰۰"))
        self.assertEqual(list(pending.context["entries"]),[deposit])

        day = jdatetime.date(1405,8,2).togregorian()
        instant = datetime(day.year,day.month,day.day,12,tzinfo=ZoneInfo("Asia/Tehran"))
        with patch("django.utils.timezone.now", return_value=instant):
            self.assertEqual(self.update_deposit(deposit).status_code,302)
            deposit.refresh_from_db()
            self.assertEqual(deposit.bank_date,jdatetime.date(1405,7,28).togregorian())
            self.assertEqual(deposit.confirmed,instant)
            self.assertEqual(Deposit.objects.count(),1)
            mehr = self.client.get("/"+MEHR)
            self.assertEqual(mehr.context["count"],"۰")
            self.assertContains(mehr,"۱۰۰٬۰۰۰ تومان بستانکار")
            text = self.client.get(reverse("summary",args=[self.unit.pk])+MEHR).json()["text"]
            self.assertEqual(text,"\n".join([
                "خلاصه‌حساب واحد ۴ — مهر ۱۴۰۵","ماندهٔ اول ماه: ۲۰۰٬۰۰۰ تومان بدهکار",
                "شارژ ماه: ۵۰۰٬۰۰۰ تومان","واریزی تأییدشده: ۸۰۰٬۰۰۰ تومان",
                "ماندهٔ پایان ماه: ۱۰۰٬۰۰۰ تومان بستانکار","تاریخ تهیه: ۲ آبان ۱۴۰۵"]))
            aban = self.client.get("/"+ABAN).context["rows"][0]
            self.assertEqual((aban["opening"],aban["paid"]),("۱۰۰٬۰۰۰ تومان بستانکار","۰"))

    def test_corrections_and_void(self):
        self.client.post("/units/add/"+MEHR, {"number":5,"amount":0,"state":"settled"})
        other = Unit.objects.get(number=5)
        entry = self.add_deposit(unit=self.unit.pk)
        self.assertContains(self.update_deposit(entry,unit=other.pk),"دلیل تغییر را وارد کنید")
        response = self.update_deposit(entry,unit=other.pk,bank_date="1405/08/01",amount=1005,reason="اصلاح فیش")
        self.assertEqual(response.status_code,302)
        rows = self.client.get("/"+ABAN).context["rows"]
        self.assertEqual(rows[0]["opening"],"۷۰۰٬۰۰۰ تومان بدهکار")
        self.assertEqual(rows[1]["paid"],"۱۰۰٫۵")
        self.assertEqual(Change.objects.get().before["unit"],self.unit.pk)
        self.update_deposit(entry,action="void",reason="تکراری")
        self.assertEqual(self.client.get("/"+ABAN).context["rows"][1]["paid"],"۰")
        self.client.post(reverse("unit_edit",args=[self.unit.pk])+MEHR,
                         {"amount":"50","state":"credit","reason":"اصلاح مانده"})
        for _ in range(2):
            self.client.post("/charge/"+MEHR,{"amount":"100"})
        self.assertEqual(self.client.get("/"+ABAN).context["rows"][0]["opening"],"۵۰ تومان بدهکار")

    def test_retry_and_invalid_date(self):
        key = str(uuid4())
        self.add_deposit(key=key)
        self.add_deposit(key=key)
        self.assertEqual(Deposit.objects.count(),1)
        response = self.client.post("/deposits/add/"+MEHR,{"key":str(uuid4()),
                                    "bank_date":"۱۴۰۵/۰۷/۳۱","amount":"1000"})
        self.assertContains(response,"تاریخ شمسی معتبر وارد کنید")
        self.assertEqual(Deposit.objects.count(),1)

    def test_private_access(self):
        self.client.post("/logout/")
        for url in ["/","/deposits/add/","/charge/","/units/add/",reverse("summary",args=[self.unit.pk])]:
            self.assertRedirects(self.client.get(url),"/login/")
        with patch("ledger.access.send_code") as gateway:
            self.client.post("/login/",{"phone":"09121111111"})
            gateway.assert_not_called()
        self.client.post("/login/",{"action":"verify","code":"000000"})
        self.assertRedirects(self.client.get("/"),"/login/")

    def test_bill_entry_and_balances(self):
        from .models import UtilityBill, BillShare
        from .dates import balance, money
        for number in range(1, 4):
            Unit.objects.create(number=number)
        url = reverse("bill_add") + MEHR
        self.assertContains(self.client.get("/"+MEHR), url)
        units = list(Unit.objects.order_by("number"))
        shares = [1502, 1501, 1501, 1501]
        payload = {"utility":"gas", "start":"۱۴۰۵/۰۶/۲۰", "end":"۱۴۰۵/۰۷/۲۰", "amount":"۶٬۰۰۴"}
        payload["amount"] = "۶٬۰۰۵"
        preview = self.client.post(url, payload)
        self.assertFalse(UtilityBill.objects.exists())
        self.assertNotContains(preview, "<th>نفرروز</th>", html=True)
        payload.update(action="confirm", preview_token=preview.context["preview_token"])
        self.assertContains(self.client.post(url, {**payload, "amount":"6006"}), "دوباره بررسی کنید")
        self.assertFalse(UtilityBill.objects.exists())
        saved = self.client.post(url, payload, follow=True)
        for row, share, unit in zip(saved.context["rows"], shares, units):
            self.assertEqual(row["bills"], money(share))
            self.assertEqual(row["closing"], balance(unit.opening + 5000000))
        next_rows = self.client.get("/"+ABAN).context["rows"]
        self.assertEqual([r["opening"] for r in next_rows], [r["closing"] for r in saved.context["rows"]])
        self.assertContains(self.client.post(url, payload), "قبلاً ثبت شده")
        self.assertEqual(BillShare.objects.count(), 4)

    def test_water_shares_change_only_with_a_reasoned_revision(self):
        from .models import BillShare, UtilityBill
        for number in range(1, 4):
            Unit.objects.create(number=number)
        units = list(Unit.objects.order_by("number"))
        for unit in units:
            self.client.post(reverse("residence_add", args=[unit.pk]),
                             {"people":1, "start":"1405/07/01", "end":""})
        url = reverse("bill_add")+MEHR
        payload = {"utility":"water", "amount":"4500", "start":"1405/07/01", "end":"1405/07/11"}
        preview = self.client.post(url, payload)
        self.assertContains(preview, "نفرروز")
        self.assertEqual([row["weight"] for row in preview.context["preview"]], [10]*4)
        self.client.post(url, {**payload, "action":"confirm", "preview_token":preview.context["preview_token"]})
        self.assertEqual(list(BillShare.objects.values_list("amount", flat=True)), [1125]*4)
        unit = units[0]
        self.client.post(reverse("residence_edit", args=[unit.pk, unit.residences.get().pk]),
                         {"people":1, "start":"1405/07/01", "end":"1405/07/06"})
        self.client.post(reverse("residence_add", args=[unit.pk]),
                         {"people":2, "start":"1405/07/06", "end":""})
        self.assertEqual(list(BillShare.objects.values_list("amount", flat=True)), [1125]*4)
        bill = UtilityBill.objects.get()
        edit = reverse("bill_edit", args=[bill.pk])+MEHR
        preview = self.client.post(edit, payload)
        confirmation = {**payload, "action":"confirm", "preview_token":preview.context["preview_token"]}
        self.assertContains(self.client.post(edit, confirmation), "دلیل اصلاح هزینه را وارد کنید")
        self.assertEqual(bill.revisions.count(), 1)
        self.assertContains(self.client.post(edit, {**confirmation, "reason":"   "}), "دلیل اصلاح هزینه")
        self.assertRedirects(self.client.post(edit, {**confirmation,"reason":"تغییر تاریخ سکونت"}), "/"+MEHR)
        self.assertContains(self.client.post(edit, {**confirmation,"reason":"ارسال مجدد"}), "دوباره بررسی کنید")
        first, second = bill.revisions.order_by("number")
        self.assertEqual([share["amount"] for share in first.snapshot["shares"]], [1125]*4)
        self.assertEqual(first.snapshot["allocation"]["details"][0]["basis"]["1"], "10")
        self.assertEqual(first.snapshot["allocation"]["details"][0]["occupancies"][0]["people"], 1)
        self.assertEqual(second.snapshot["allocation"]["details"][0]["basis"]["1"], "15")
        self.assertEqual(second.reason, "تغییر تاریخ سکونت")
        self.assertEqual(list(BillShare.objects.order_by("unit__number").values_list("amount", flat=True)),
                         [1500, 1000, 1000, 1000])
        history = self.client.get(reverse("bill_history",args=[bill.pk])+MEHR)
        self.assertContains(history,"روش تقسیم و ورودی‌های این نسخه")
        self.assertContains(history,second.reason)

    def test_bill_edit_moves_shares_only_after_confirmation(self):
        from .models import BillShare, UtilityBill
        for number in range(1, 4):
            Unit.objects.create(number=number)
        for unit in Unit.objects.all():
            self.client.post(reverse("residence_add", args=[unit.pk]),
                             {"people":unit.number, "start":"1405/07/01", "end":""})
        bill = UtilityBill.objects.create(utility="gas", start=jdatetime.date(1405,7,1).togregorian(),
                                         end=jdatetime.date(1405,7,11).togregorian(), amount=4000,
                                         source="workbook")
        for unit in Unit.objects.all():
            BillShare.objects.create(bill=bill, unit=unit, amount=1000)
        url = reverse("bill_edit", args=[bill.pk])+MEHR
        self.assertContains(self.client.get("/"+MEHR), url)
        self.assertEqual(self.client.get(url).context["form"].initial["amount"],4000)
        payload = {"utility":"water", "amount":"10000", "start":"1405/08/01", "end":"1405/08/11"}
        preview = self.client.post(url, payload)
        self.assertContains(preview, "نفرروز")
        self.assertEqual([row["weight"] for row in preview.context["preview"]], [10,20,30,40])
        bill.refresh_from_db()
        self.assertEqual((bill.utility,bill.amount),("gas",4000))
        confirmed = self.client.post(url, {**payload, "action":"confirm", "reason":"اصلاح دوره و نوع قبض",
                                          "preview_token":preview.context["preview_token"]}, follow=True)
        self.assertEqual([r["bills"] for r in confirmed.context["rows"]], ["۱۰۰","۲۰۰","۳۰۰","۴۰۰"])
        self.assertEqual([r["bills"] for r in self.client.get("/"+MEHR).context["rows"]], ["۰"]*4)
        self.assertEqual(UtilityBill.objects.count(),1)
        bill.refresh_from_db()
        self.assertEqual((bill.utility,bill.amount,bill.source),("water",10000,"workbook"))

    def test_bill_void_removes_shares_and_preserves_history(self):
        from .models import BillShare, UtilityBill
        for number in range(1, 4):
            Unit.objects.create(number=number)
        bill = UtilityBill.objects.create(
            utility="gas", start=jdatetime.date(1405, 7, 1).togregorian(),
            end=jdatetime.date(1405, 7, 11).togregorian(), amount=10000, source="manual",
        )
        for unit in Unit.objects.all():
            BillShare.objects.create(bill=bill, unit=unit, amount=unit.number * 1000)
        url = reverse("bill_void", args=[bill.pk])
        self.assertContains(self.client.get("/"+MEHR), url)
        self.assertContains(self.client.get(url), "تأیید ابطال قبض")
        self.assertContains(self.client.post(url, {"reason":"قبض اشتباه"}), "دکمهٔ تأیید")
        self.assertEqual(self.client.post(url, {"action":"confirm","reason":" "}).status_code,200)
        self.assertEqual([r["bills"] for r in self.client.get("/"+MEHR).context["rows"]],
                         ["۱۰۰","۲۰۰","۳۰۰","۴۰۰"])
        confirmation = self.client.post(url, {"action":"confirm","reason":"قبض اشتباه"}, follow=True)
        self.assertContains(confirmation, "باطل‌شده")
        self.assertContains(confirmation, "قبض اشتباه")
        self.assertEqual([r["bills"] for r in confirmation.context["rows"]], ["۰"]*4)
        later = self.client.get("/"+ABAN).context["rows"]
        self.assertEqual([r["opening"] for r in later], [r["closing"] for r in confirmation.context["rows"]])
        self.client.post(url, {"action":"confirm","reason":"دلیل دیگر"})
        bill.refresh_from_db()
        self.assertEqual(bill.void_reason,"قبض اشتباه")
        self.assertIsNotNone(bill.voided_at)
        self.assertEqual(bill.shares.count(),4)
        baseline, void_version = bill.revisions.order_by("number")
        self.assertFalse(baseline.snapshot["voided"])
        self.assertTrue(void_version.snapshot["voided"])
        self.assertEqual(void_version.reason, "قبض اشتباه")
        self.assertEqual(baseline.snapshot["shares"], void_version.snapshot["shares"])
        self.assertEqual(self.client.get(reverse("bill_edit", args=[bill.pk])).status_code,404)
        replacement = {"utility":"gas","start":"1405/07/01","end":"1405/07/11","amount":"2000"}
        add_url = reverse("bill_add")+MEHR
        preview = self.client.post(add_url,replacement)
        self.assertEqual(self.client.post(add_url,{**replacement,"action":"confirm",
                         "preview_token":preview.context["preview_token"]}).status_code,302)
        self.assertEqual(UtilityBill.objects.count(),2)

    def test_advance_settlement_carries_credit_and_posts_late_correction(self):
        from .models import BillShare, Settlement, SettlementCorrection, UtilityBill

        self.unit.opening = 0
        self.unit.save(update_fields=["opening"])
        self.client.post(reverse("charge")+MEHR, {"amount":"2000000"})
        self.add_deposit(unit=self.unit.pk, amount="20000000")
        bill = UtilityBill.objects.create(
            utility="gas", start=jdatetime.date(1405, 7, 1).togregorian(),
            end=jdatetime.date(1405, 7, 11).togregorian(), amount=17000000, source="manual",
        )
        BillShare.objects.create(bill=bill, unit=self.unit, amount=bill.amount)
        before = self.client.get("/"+MEHR).context["rows"][0]
        self.assertEqual(before["closing"], "۰ تومان · تسویه")
        self.assertEqual(before["bills"], "۱٬۷۰۰٬۰۰۰")

        url = reverse("settle_month")+MEHR
        preview = self.client.get(url)
        self.assertContains(preview, "−۳۰۰٬۰۰۰")
        self.assertFalse(Settlement.objects.exists())
        payload = {"action":"confirm", "preview_token":preview.context["preview_token"]}
        self.client.post(url, payload)
        self.client.post(url, payload)
        line = Settlement.objects.get().lines.get()
        self.assertEqual((line.advance, line.actual, line.adjustment), (20000000, 17000000, -3000000))
        result = self.client.get("/"+MEHR).context["rows"][0]
        self.assertEqual(result["closing"], "۳۰۰٬۰۰۰ تومان بستانکار")
        self.assertEqual(self.client.get("/"+ABAN).context["rows"][0]["opening"], result["closing"])
        statement_url = reverse("summary", args=[self.unit.pk])+MEHR
        self.assertIn("تعدیل تسویه: −۳۰۰٬۰۰۰ تومان", self.client.get(statement_url).json()["text"])

        with patch("ledger.settlements.current_month", return_value=jdatetime.date(1405, 8, 1).togregorian()):
            self.client.post(reverse("bill_void", args=[bill.pk]), {"action":"confirm","reason":"تکراری"})
        correction = SettlementCorrection.objects.get()
        self.assertEqual((correction.line_id, correction.amount), (line.pk, -17000000))
        self.assertEqual(self.client.get("/"+MEHR).context["rows"][0]["closing"], result["closing"])
        self.assertEqual(self.client.get("/"+ABAN).context["rows"][0]["closing"],
                         "۲٬۰۰۰٬۰۰۰ تومان بستانکار")

    def test_payments_stay_with_the_selected_person(self):
        from .models import AccountPerson

        def add_person(name, role, start, end=""):
            url = reverse("person_add", args=[self.unit.pk])+MEHR
            response = self.client.post(url, {"name":name, "role":role, "start":start, "end":end})
            self.assertEqual(response.status_code,302)
            return self.unit.people.get(name=name)

        owner = add_person("مالک نمونه", AccountPerson.Role.OWNER, "1405/07/01")
        previous = add_person("ساکن قبلی", AccountPerson.Role.RESIDENT, "1405/07/01", "1405/07/15")
        resident = add_person("ساکن جدید", AccountPerson.Role.RESIDENT, "1405/07/15")
        self.client.post(reverse("allocate_opening", args=[self.unit.pk])+MEHR,
                         {str(owner.pk):100, "reason":"مانده متعلق به مالک"})
        self.client.post(reverse("allocate_accounts", args=[self.unit.pk])+MEHR,
                         {str(owner.pk):40, str(previous.pk):60, "reason":"تقسیم شارژ"})
        day = jdatetime.date(1405, 7, 28).togregorian()
        with patch("ledger.views.timezone.localdate", return_value=day):
            paid = self.add_deposit(unit=self.unit.pk, amount="3000000")
            self.assertEqual(paid.person_id,resident.pk)
            self.add_deposit(unit=self.unit.pk, person=owner.pk, amount="500000")
            response = self.client.get(reverse("unit_accounts", args=[self.unit.pk])+MEHR)
            rows = {r["person"].pk:r for r in response.context["rows"]}
            self.assertEqual(rows[owner.pk]["closing"], "۳۵۰٬۰۰۰ تومان بدهکار")
            self.assertEqual(rows[previous.pk]["closing"], "۳۰۰٬۰۰۰ تومان بدهکار")
            self.assertEqual(rows[resident.pk]["closing"], "۳۰۰٬۰۰۰ تومان بستانکار")
            self.assertEqual(rows[previous.pk]["paid"], "۰")
            self.assertContains(response,"ساکن فعلی")
        other = Unit.objects.create(number=5)
        invalid = self.client.post(reverse("deposit_add")+MEHR, {"key":str(uuid4()), "bank_date":"1405/07/28",
                                    "amount":"1000", "unit":other.pk, "person":owner.pk})
        self.assertContains(invalid,"شخص انتخاب‌شده باید متعلق به همین واحد باشد")
        later = self.client.get(reverse("unit_accounts", args=[self.unit.pk])+ABAN)
        self.assertEqual({r["person"].pk:r["opening"] for r in later.context["rows"]},
                         {key:row["closing"] for key,row in rows.items()})

    def test_move_out_proration_is_reviewed_and_saved_per_person(self):
        from .models import AccountAllocation, AccountPerson

        def create(name, role, start, end=None):
            return AccountPerson.objects.create(
                unit=self.unit, name=name, role=role, start=jdatetime.date(1405, 7, start).togregorian(),
                end=jdatetime.date(1405, 7, end).togregorian() if end else None,
            )

        owner = create("مالک نمونه", "owner", 1)
        previous = create("ساکن قبلی", "resident", 1, 11)
        new = create("ساکن جدید", "resident", 16)
        self.client.post(reverse("charge")+MEHR, {"amount":"900000"})
        url = reverse("prorate_accounts", args=[self.unit.pk])+MEHR
        suggestion = self.client.get(url)
        self.assertEqual([(r["days"], r["amount"]) for r in suggestion.context["rows"]],
                         [("۵","+۱۵۰٬۰۰۰"),("۱۰","+۳۰۰٬۰۰۰"),("۱۵","+۴۵۰٬۰۰۰")])
        data = {str(owner.pk):4, str(previous.pk):11, str(new.pk):15, "reason":"توافق زمان تحویل"}
        self.assertContains(self.client.post(url, {**data, str(owner.pk):5}), "جمع روزهای سهم")
        preview = self.client.post(url, data)
        self.assertEqual([r["amount"] for r in preview.context["rows"]],
                         ["+۱۲۰٬۰۰۰","+۳۳۰٬۰۰۰","+۴۵۰٬۰۰۰"])
        self.assertFalse(AccountAllocation.objects.exists())
        confirmation = {**data, "action":"confirm", "preview_token":preview.context["preview_token"]}
        self.assertContains(self.client.post(url, {**confirmation, str(owner.pk):3}), "دوباره بررسی کنید")
        self.assertFalse(AccountAllocation.objects.exists())
        result = self.client.post(url, confirmation, follow=True)
        people = {r["person"].pk:r["due"] for r in result.context["rows"] if r["person"]}
        self.assertEqual(people, {owner.pk:"۱۲۰٬۰۰۰ تومان بدهکار", previous.pk:"۳۳۰٬۰۰۰ تومان بدهکار",
                                  new.pk:"۴۵۰٬۰۰۰ تومان بدهکار"})
        self.assertEqual(list(AccountAllocation.objects.order_by("person_id").values_list("days", flat=True)),
                         [4,11,15])
        self.assertEqual(Change.objects.get(subject__startswith="account-allocation").reason, "توافق زمان تحویل")

    def test_cash_receipts_and_partial_bill_payments(self):
        from .models import BillPayment, BillShare, UtilityBill

        cash = reverse("cash_dashboard")
        opening = reverse("cash_opening")
        self.assertContains(self.client.get(cash+MEHR), "موجودی اولیه ثبت نشده است")
        self.assertRedirects(self.client.post(opening+MEHR, {"amount":"1000000"}), cash+MEHR)
        self.add_deposit(unit=self.unit.pk, amount="3000000")
        self.add_deposit(amount="9000000")
        voided = self.add_deposit(unit=self.unit.pk, amount="5000000")
        voided.void = True
        voided.save(update_fields=["void"])
        bill = UtilityBill.objects.create(
            utility="electricity", start=jdatetime.date(1405, 7, 1).togregorian(),
            end=jdatetime.date(1405, 7, 11).togregorian(), amount=6000000, source="manual",
        )
        BillShare.objects.create(bill=bill, unit=self.unit, amount=bill.amount)
        before = self.client.get(cash+MEHR).context
        self.assertEqual((before["opening"], before["incoming"], before["outgoing"], before["closing"]),
                         (10000000, 3000000, 0, 13000000))
        unit_balance = self.client.get("/"+MEHR).context["rows"][0]["closing"]

        pay = reverse("bill_payments", args=[bill.pk])+MEHR
        self.assertContains(self.client.get("/"+MEHR), "ثبت پرداخت قبض")
        partial = {"key":str(uuid4()), "paid_on":"1405/07/29", "amount":"200000", "reference":"0012"}
        self.assertRedirects(self.client.post(pay, partial), cash+MEHR)
        self.assertRedirects(self.client.post(pay, partial), cash+MEHR)
        self.assertEqual(BillPayment.objects.count(),1)
        self.assertContains(self.client.get(pay), "ماندهٔ پرداخت‌نشده ۴۰۰٬۰۰۰ تومان")
        last = {"key":str(uuid4()), "paid_on":"1405/08/02", "amount":"400000"}
        self.assertContains(self.client.post(pay, {**last, "amount":"400001"}), "از ماندهٔ پرداخت‌نشده بیشتر است")
        self.assertRedirects(self.client.post(pay, last), cash+ABAN)

        mehr = self.client.get(cash+MEHR).context
        aban = self.client.get(cash+ABAN).context
        self.assertEqual((mehr["outgoing"], mehr["closing"]), (2000000, 11000000))
        self.assertEqual((aban["opening"], aban["outgoing"], aban["closing"]), (11000000, 4000000, 7000000))
        self.assertEqual([row["balance"] for row in mehr["movements"]], [13000000, 11000000])
        self.assertEqual(self.client.get("/"+MEHR).context["rows"][0]["closing"],unit_balance)
        self.assertContains(self.client.get(pay), "ماندهٔ پرداخت‌نشده ۰ تومان")
        self.client.post(reverse("bill_void", args=[bill.pk]), {"action":"confirm","reason":"قبض باطل شد"})
        self.assertEqual(self.client.get(cash+ABAN).context["closing"], 7000000)

    def test_personal_bill_payments_and_cash_reimbursements(self):
        from .models import AccountPerson, BillPayment, BillReimbursement, BillShare, UtilityBill

        cash = reverse("cash_dashboard")
        self.client.post(reverse("cash_opening")+MEHR, {"amount":"1000000"})
        owner = AccountPerson.objects.create(
            unit=self.unit, name="مالک نمونه", role=AccountPerson.Role.OWNER,
            start=jdatetime.date(1405, 7, 1).togregorian(),
        )
        bill = UtilityBill.objects.create(
            utility="gas", start=jdatetime.date(1405, 7, 1).togregorian(),
            end=jdatetime.date(1405, 7, 11).togregorian(), amount=6000000, source="manual",
        )
        BillShare.objects.create(bill=bill, unit=self.unit, amount=bill.amount)
        original = self.client.get("/"+MEHR).context["rows"][0]["closing"]
        pay = reverse("bill_payments", args=[bill.pk])+MEHR
        owner_payment = {"key":str(uuid4()), "paid_on":"1405/07/28", "amount":"400000", "source":"owner"}
        self.assertContains(self.client.post(pay, owner_payment), "مالک پرداخت‌کننده را انتخاب کنید")
        self.assertRedirects(self.client.post(pay, {**owner_payment,"owner":owner.pk}), cash+MEHR)
        manager_payment = {"key":str(uuid4()), "paid_on":"1405/07/29", "amount":"200000", "source":"manager"}
        self.assertRedirects(self.client.post(pay, manager_payment), cash+MEHR)
        self.assertContains(self.client.get(pay), "ماندهٔ پرداخت‌نشده ۰ تومان")
        cash_before = self.client.get(cash+MEHR)
        self.assertContains(cash_before,owner.name)
        self.assertEqual((cash_before.context["closing"], cash_before.context["total_payables"]),
                         (10000000, 6000000))

        manager = BillPayment.objects.get(source="manager")
        manager_url = reverse("reimburse_bill", args=[manager.pk])+MEHR
        partial = {"key":str(uuid4()), "paid_on":"1405/07/30", "amount":"50000"}
        self.assertContains(self.client.post(manager_url, {**partial,"paid_on":"1405/07/28"}), "روز پرداخت شخصی")
        self.assertRedirects(self.client.post(manager_url, partial), cash+MEHR)
        self.assertRedirects(self.client.post(manager_url, partial), cash+MEHR)
        self.assertEqual(BillReimbursement.objects.count(),1)
        self.assertContains(self.client.get(manager_url), "ماندهٔ طلب ۱۵۰٬۰۰۰ تومان")
        owner_url = reverse("reimburse_bill", args=[BillPayment.objects.get(source="owner").pk])+ABAN
        final = {"key":str(uuid4()), "paid_on":"1405/08/02", "amount":"400000"}
        self.assertContains(self.client.post(owner_url, {**final,"amount":"400001"}), "از ماندهٔ طلب بیشتر است")
        self.assertRedirects(self.client.post(owner_url, final), cash+ABAN)

        result = self.client.get(cash+ABAN)
        self.assertEqual((result.context["opening"], result.context["reimbursed"],
                          result.context["closing"], result.context["total_payables"]),
                         (9500000, 4000000, 5500000, 1500000))
        self.assertContains(result,"بازپرداخت به مالک نمونه")
        self.assertEqual(self.client.get("/"+MEHR).context["rows"][0]["closing"],original)
        self.assertEqual(self.client.get("/"+ABAN).context["rows"][0]["opening"],original)
        self.assertEqual(UtilityBill.objects.count(),1)
        self.assertEqual(BillShare.objects.get().amount,6000000)

    def test_configurable_expense_uses_reviewed_subset_and_mixed_split(self):
        from .models import ExpenseType, UtilityBill

        type_url = reverse("expense_types")+MEHR
        self.assertRedirects(self.client.post(type_url, {"name":"نظافت راهرو"}), type_url)
        category = ExpenseType.objects.get(name="نظافت راهرو")
        excluded = Unit.objects.create(number=1, area=70)
        included = Unit.objects.create(number=2)
        self.client.post(reverse("unit_area", args=[included.pk])+MEHR, {"area":"50"})
        self.client.post(reverse("unit_area", args=[self.unit.pk])+MEHR, {"area":"150"})
        url = reverse("bill_add")+MEHR
        payload = {"utility":f"type:{category.pk}", "participants":[included.pk, self.unit.pk],
                   "start":"1405/07/01", "end":"1405/07/11", "amount":"100000",
                   "method":"mixed", "percent_equal":30, "percent_area":70}
        self.assertContains(self.client.post(url, {**payload,"percent_area":60}), "مجموع درصدهای")
        preview = self.client.post(url, payload)
        self.assertContains(preview, "جزئیات محاسبه و گرد کردن")
        self.assertEqual([(r["unit"],r["share"]) for r in preview.context["preview"]],
                         [(2,32500),(4,67500)])
        self.assertFalse(UtilityBill.objects.exists())
        confirm = {**payload,"action":"confirm","preview_token":preview.context["preview_token"]}
        self.assertContains(self.client.post(url, {**confirm,"participants":[included.pk]}), "دوباره بررسی کنید")
        self.assertFalse(UtilityBill.objects.exists())
        self.assertRedirects(self.client.post(url, confirm), "/"+MEHR)
        self.assertRedirects(self.client.post(url, confirm), "/"+MEHR)
        bill = UtilityBill.objects.get()
        self.assertEqual(bill.expense_type, category)
        self.assertEqual(dict(bill.shares.values_list("unit_id","amount")), {included.pk:32500,self.unit.pk:67500})
        self.assertFalse(bill.shares.filter(unit=excluded).exists())
        self.assertContains(self.client.get("/"+MEHR), category.name)
        self.client.post(reverse("unit_area", args=[included.pk])+MEHR, {"area":"100"})
        self.assertEqual(bill.shares.get(unit=included).amount,32500)

        edit = reverse("bill_edit", args=[bill.pk])+MEHR
        self.assertEqual(self.client.get(edit).context["form"].initial["participants"], [included.pk,self.unit.pk])
        updated = {**payload,"participants":[self.unit.pk],"method":"equal"}
        preview = self.client.post(edit, updated)
        self.assertRedirects(self.client.post(edit, {**updated,"action":"confirm","reason":"اصلاح واحدهای مشمول",
                             "preview_token":preview.context["preview_token"]}), "/"+MEHR)
        self.assertEqual(list(bill.shares.values_list("unit_id","amount")), [(self.unit.pk,100000)])

    def test_configurable_methods_use_correct_basis_and_whole_toman_rounding(self):
        other = Unit.objects.create(number=1)
        for unit, people, start in [(self.unit, 2, "1405/07/06"), (other, 1, "1405/07/01")]:
            self.client.post(reverse("residence_add",args=[unit.pk]),
                             {"people":people,"start":start,"end":""})
        url = reverse("bill_add")+MEHR
        common = {"utility":"gas", "participants":[other.pk,self.unit.pk], "amount":"1010",
                  "start":"1405/07/01","end":"1405/07/11"}
        cases = [
            ({"method":"equal"}, [510,500]),
            ({"method":"people"}, [340,670]),
            ({"method":"occupant_days"}, [510,500]),
            ({"method":"consumption", f"consumption_{other.pk}":"3",
              f"consumption_{self.unit.pk}":"1"}, [760,250]),
            ({"method":"manual", f"manual_{other.pk}":"260",
              f"manual_{self.unit.pk}":"750"}, [260,750]),
        ]
        for fields, expected in cases:
            with self.subTest(method=fields["method"]):
                response = self.client.post(url, {**common, **fields})
                self.assertEqual([row["share"] for row in response.context["preview"]], expected)
        self.assertContains(self.client.post(url, {**common,"method":"equal","amount":"1011"}), "تومان صحیح")

    def test_expense_draft_resumes_without_posting_until_confirmation(self):
        from datetime import timedelta
        from django.utils import timezone
        from .models import BillShare, ExpenseDraft, ExpenseType, UtilityBill

        category = ExpenseType.objects.create(name="نظافت راهرو")
        url = reverse("bill_add")+MEHR
        drafts = reverse("bill_drafts")+MEHR
        original_cash = self.client.get(reverse("cash_dashboard")+MEHR).context["closing"]
        opening_report = self.client.get("/"+MEHR).context["rows"][0]["closing"]
        key = str(uuid4())
        partial = {"action":"draft", "draft_key":key, "utility":f"type:{category.pk}",
                   "method":"manual", "participants":[self.unit.pk]}
        saved_at = timezone.now()
        with patch("django.utils.timezone.now", return_value=saved_at):
            response = self.client.post(url, partial)
            self.assertEqual(self.client.post(url, partial).url, response.url)
        draft = ExpenseDraft.objects.get()
        self.assertContains(self.client.get(drafts), category.name)
        self.assertEqual(response.url, reverse("bill_draft_edit", args=[draft.pk])+MEHR)
        reloaded = self.client.get(response.url)
        self.assertEqual(reloaded.context["form"].initial["participants"], [str(self.unit.pk)])
        revision = reloaded.context["draft_revision"]
        complete = {**partial, "draft_revision":revision, "start":"1405/07/01",
                    "end":"1405/07/11", "amount":"15000", f"manual_{self.unit.pk}":"15000"}
        with patch("django.utils.timezone.now", return_value=saved_at+timedelta(minutes=1)):
            self.assertRedirects(self.client.post(response.url, complete), response.url)
        self.assertContains(self.client.post(response.url, partial | {"draft_revision":revision}),
                            "نسخهٔ جدیدتری از پیش‌نویس")
        editing = self.client.get(response.url)
        self.assertEqual(editing.context["form"].initial["amount"], "15000")
        complete["draft_revision"] = editing.context["draft_revision"]
        preview = self.client.post(response.url, {**complete, "action":"preview"})
        self.assertEqual(preview.context["preview"][0]["share"], 15000)
        self.assertFalse(UtilityBill.objects.exists())
        self.assertFalse(BillShare.objects.exists())
        self.assertEqual(self.client.get("/"+MEHR).context["rows"][0]["closing"], opening_report)
        self.assertEqual(self.client.get(reverse("cash_dashboard")+MEHR).context["closing"], original_cash)

        recorded_at = saved_at+timedelta(minutes=2)
        confirmation = {**complete,"action":"confirm","preview_token":preview.context["preview_token"]}
        with patch("django.utils.timezone.now", return_value=recorded_at):
            self.assertRedirects(self.client.post(response.url, confirmation), "/"+MEHR)
            self.assertRedirects(self.client.post(response.url, confirmation), "/"+MEHR)
        bill = UtilityBill.objects.get()
        self.assertEqual(bill.recorded_at, recorded_at)
        self.assertEqual(draft.pk, bill.expensedraft.pk)
        self.assertContains(self.client.get(drafts), "پیش‌نویس بازی وجود ندارد")
        self.assertContains(self.client.get("/"+MEHR), "تاریخ ثبت هزینه")
        self.assertEqual(self.client.get(reverse("cash_dashboard")+MEHR).context["closing"], original_cash)

        edit = reverse("bill_edit", args=[bill.pk])+MEHR
        revised = {**complete,"amount":"20000",f"manual_{self.unit.pk}":"20000","action":"preview"}
        preview = self.client.post(edit, revised)
        self.assertEqual(self.client.post(edit, {**revised,"action":"confirm","reason":"اصلاح مبلغ",
                         "preview_token":preview.context["preview_token"]}).status_code,302)
        bill.refresh_from_db()
        self.assertEqual(bill.recorded_at, recorded_at)
        self.assertEqual(bill.amount, 20000)

    def test_expense_assigns_each_share_to_a_person_from_its_unit(self):
        from .models import BillShare, Charge, UtilityBill

        Charge.objects.all().delete()
        start = jdatetime.date(1405, 7, 1).togregorian()
        move = jdatetime.date(1405, 7, 10).togregorian()
        other = Unit.objects.create(number=5)
        owner = self.unit.people.create(name="مالک واحد چهار", role="owner", start=start)
        resident = self.unit.people.create(name="ساکن واحد چهار", role="resident", start=start)
        former = other.people.create(name="ساکن قبلی واحد پنج", role="resident", start=start, end=move)
        self.client.post(reverse("allocate_accounts", args=[self.unit.pk])+MEHR,
                         {str(resident.pk):100, "reason":"سهم هزینه‌های ماهانه"})
        fallback = UtilityBill.objects.create(utility="gas", start=start, end=move, amount=3000, source="manual")
        BillShare.objects.create(bill=fallback, unit=self.unit, amount=fallback.amount)
        first_field, second_field = f"responsible_{self.unit.pk}", f"responsible_{other.pk}"
        payload = {"utility":"electricity", "method":"equal", "amount":"20000",
                   "start":"1405/07/01", "end":"1405/07/11", "participants":[self.unit.pk, other.pk],
                   first_field:owner.pk, second_field:former.pk}
        url = reverse("bill_add")+MEHR
        invalid = self.client.post(url, {**payload, first_field:former.pk, "action":"preview"})
        self.assertIn(first_field, invalid.context["form"].errors)

        saved = self.client.post(url, {**payload, "action":"draft"})
        draft = self.client.get(saved.url)
        self.assertEqual(draft.context["form"][first_field].value(), str(owner.pk))
        draft_data = {**payload, "draft_revision":draft.context["draft_revision"]}
        preview = self.client.post(saved.url, {**draft_data, "action":"preview"})
        self.assertEqual([row["responsibility"]["id"] for row in preview.context["preview"]],
                         [owner.pk, former.pk])
        confirm = {**draft_data, "action":"confirm", "preview_token":preview.context["preview_token"]}
        stale = self.client.post(saved.url, {**confirm, first_field:resident.pk})
        self.assertContains(stale, "دوباره بررسی کنید")
        self.assertFalse(UtilityBill.objects.filter(utility="electricity").exists())
        self.assertRedirects(self.client.post(saved.url, confirm), "/"+MEHR)
        bill = UtilityBill.objects.get(utility="electricity")
        self.assertEqual(dict(bill.shares.values_list("unit_id", "responsible_person_id")),
                         {self.unit.pk:owner.pk, other.pk:former.pk})
        for unit, person, expected in [(self.unit, owner, "۱٬۰۰۰"), (self.unit, resident, "۳۰۰"),
                                       (other, former, "۱٬۰۰۰")]:
            accounts = self.client.get(reverse("unit_accounts", args=[unit.pk])+MEHR)
            due = {row["person"]:row["due"] for row in accounts.context["rows"]}
            self.assertEqual(due[person], f"{expected} تومان بدهکار")
        proration = self.client.get(reverse("prorate_accounts", args=[self.unit.pk])+MEHR)
        self.assertEqual(proration.context["amount"], "۳۰۰")
        self.assertContains(self.client.get(reverse("bill_history", args=[bill.pk])+MEHR), former.name)

    def test_settled_expense_reassignment_posts_a_person_only_correction(self):
        from .models import Settlement, SettlementCorrection, UtilityBill

        start = jdatetime.date(1405, 7, 1).togregorian()
        next_month = jdatetime.date(1405, 8, 1).togregorian()
        owner = self.unit.people.create(name="مالک نمونه", role="owner", start=start)
        resident = self.unit.people.create(name="ساکن نمونه", role="resident", start=start)
        self.client.post(reverse("allocate_accounts", args=[self.unit.pk])+MEHR,
                         {str(resident.pk):100, "reason":"شارژ علی‌الحساب ساکن"})
        self.add_deposit(unit=self.unit.pk, person=resident.pk, amount="5000000")
        responsible = f"responsible_{self.unit.pk}"
        payload = {"utility":"gas", "method":"equal", "amount":"1000000",
                   "start":"1405/07/01", "end":"1405/07/11", "participants":[self.unit.pk], responsible:owner.pk}

        def confirm(url, data):
            preview = self.client.post(url, {**data, "action":"preview"})
            return self.client.post(url, {**data, "action":"confirm",
                                          "preview_token":preview.context["preview_token"]})

        def due(month):
            response = self.client.get(reverse("unit_accounts", args=[self.unit.pk])+month)
            return {row["person"]:row["due"] for row in response.context["rows"]}

        self.assertRedirects(confirm(reverse("bill_add")+MEHR, payload), "/"+MEHR)
        bill = UtilityBill.objects.get()
        self.assertEqual(due(MEHR)[owner], "۰ تومان · تسویه")
        settle = reverse("settle_month")+MEHR
        preview = self.client.get(settle)
        self.assertContains(preview, owner.name)
        self.assertRedirects(self.client.post(settle, {"action":"confirm",
                             "preview_token":preview.context["preview_token"]}), "/"+MEHR)
        line = Settlement.objects.get().lines.get()
        self.assertEqual(line.person_amounts, {str(owner.pk):1000000})
        settled_due = due(MEHR)
        self.assertEqual(settled_due[owner], "۱۰۰٬۰۰۰ تومان بدهکار")
        self.assertEqual(settled_due[resident], "۰ تومان · تسویه")
        settled_total = self.client.get("/"+MEHR).context["rows"][0]["closing"]
        edit = reverse("bill_edit", args=[bill.pk])+MEHR
        self.assertEqual(self.client.get(edit).context["form"][responsible].value(), owner.pk)
        with patch("ledger.settlements.current_month", return_value=next_month):
            self.assertRedirects(confirm(edit, {**payload, responsible:resident.pk, "reason":"اصلاح مسئول"}), "/"+MEHR)
            correction = SettlementCorrection.objects.get()
            self.assertEqual((correction.amount, correction.person_amounts),
                             (0, {str(owner.pk):-1000000, str(resident.pk):1000000}))
            self.assertEqual(due(MEHR), settled_due)
            self.assertEqual(due(ABAN)[owner], "۱۰۰٬۰۰۰ تومان بستانکار")
            self.assertEqual(due(ABAN)[resident], "۱۰۰٬۰۰۰ تومان بدهکار")
            self.assertEqual(self.client.get("/"+ABAN).context["rows"][0]["closing"], settled_total)
            self.client.post(reverse("bill_void", args=[bill.pk]), {"action":"confirm", "reason":"قبض تکراری"})
        reversal = SettlementCorrection.objects.latest("pk")
        self.assertEqual((reversal.amount, reversal.person_amounts), (-1000000, {str(resident.pk):-1000000}))
        self.assertEqual(due(ABAN)[resident], "۰ تومان · تسویه")
        history = self.client.get(reverse("bill_history", args=[bill.pk])+MEHR)
        self.assertContains(history, owner.name)
        self.assertContains(history, resident.name)

    def test_receipts_pay_oldest_debt_in_the_same_account(self):
        from .models import BillShare, Charge, UtilityBill

        Charge.objects.all().delete()
        start = jdatetime.date(1405, 7, 1).togregorian()
        owner = self.unit.people.create(name="مالک", role="owner", start=start)
        resident = self.unit.people.create(name="ساکن", role="resident", start=start)
        self.client.post(reverse("allocate_opening", args=[self.unit.pk])+MEHR,
                         {str(owner.pk):100, "reason":"ماندهٔ مالک"})
        for utility, person, amount, end in [
            ("gas", owner, 3000000, jdatetime.date(1405, 7, 10)),
            ("electricity", resident, 4000000, jdatetime.date(1405, 7, 12)),
            ("gas", owner, 2000000, jdatetime.date(1405, 8, 10)),
        ]:
            bill = UtilityBill.objects.create(utility=utility, amount=amount, start=start,
                                              end=end.togregorian(), source="manual")
            BillShare.objects.create(bill=bill, unit=self.unit, amount=amount, responsible_person=person)
        receipt = self.add_deposit(unit=self.unit.pk, person=owner.pk, amount="4000000", bank_date="1405/07/05")
        credit = self.add_deposit(unit=self.unit.pk, person=owner.pk, amount="4000000", bank_date="1405/08/05")
        self.add_deposit(amount="9000000")
        url = reverse("unit_accounts", args=[self.unit.pk])

        def balances(response, person):
            row = next(row for row in response.context["rows"] if row["person"] == person)
            return [debt["remaining"] for debt in row["debts"]], row["credit"]

        mehr = self.client.get(url+MEHR)
        self.assertContains(mehr, reverse("deposit_edit", args=[receipt.pk]))
        self.assertEqual(balances(mehr, owner), ([0, 1000000], 0))
        self.assertEqual(balances(mehr, resident), ([4000000], 0))
        aban = self.client.get(url+ABAN)
        self.assertEqual(balances(aban, owner), ([0, 0, 0], 1000000))
        self.assertEqual(balances(aban, resident), ([4000000], 0))
        owner_row = next(row for row in aban.context["rows"] if row["person"] == owner)
        self.assertEqual(
            [[(allocation["entry"].deposit_id, allocation["amount"]) for allocation in debt["allocations"]]
             for debt in owner_row["debts"]],
            [[(receipt.pk, 2000000)], [(receipt.pk, 2000000), (credit.pk, 1000000)], [(credit.pk, 2000000)]],
        )
        self.assertEqual(self.update_deposit(receipt, action="void", reason="واریز تکراری").status_code, 302)
        self.assertEqual(balances(self.client.get(url+MEHR), owner), ([2000000, 3000000], 0))
        self.assertEqual(balances(self.client.get(url+ABAN), owner), ([0, 1000000, 2000000], 0))

    def test_day_level_start_and_unit_opening_details(self):
        from .models import Building

        Building.objects.all().delete()
        self.assertRedirects(self.client.post(reverse("start"), {"start":"۱۴۰۵/۰۷/۱۵"}), "/"+MEHR)
        start = jdatetime.date(1405, 7, 15).togregorian()
        self.assertEqual(Building.objects.get().start, start)
        self.assertEqual(self.client.get("/?month=1405/06").status_code, 404)
        self.assertContains(self.client.get("/"+MEHR), "۱۵ مهر ۱۴۰۵")

        data = {"number":"7", "state":"debt", "amount":"12000", "opening_note":"مانده از دفتر قبلی",
                "floor":"-1", "occupancy":"vacant"}
        self.assertRedirects(self.client.post(reverse("unit_add")+MEHR, data), "/"+MEHR)
        unit = Unit.objects.get(number=7)
        self.assertEqual((unit.floor, unit.occupancy, unit.opening_note), (-1, "vacant", data["opening_note"]))
        edit = reverse("unit_edit", args=[unit.pk])+MEHR
        self.assertRedirects(self.client.post(edit, {**data, "floor":"0", "occupancy":"occupied"}), "/"+MEHR)
        invalid = self.client.post(edit, {**data, "opening_note":"توضیح تازه"})
        self.assertContains(invalid, "دلیل اصلاح ماندهٔ اولیه را وارد کنید.")
        self.assertRedirects(self.client.post(edit, {**data, "floor":"0", "occupancy":"occupied",
                             "opening_note":"توضیح تازه", "reason":"تطبیق دفتر"}), "/"+MEHR)
        change = Change.objects.get(subject=f"unit:{unit.pk}")
        self.assertEqual((change.before["opening_note"], change.after["opening_note"]),
                         (data["opening_note"], "توضیح تازه"))
        accounts = self.client.get(reverse("unit_accounts", args=[unit.pk])+MEHR)
        self.assertContains(accounts, "توضیح تازه")
        self.assertContains(accounts, "طبقهٔ ۰")
        self.assertEqual(accounts.context["rows"][0]["debts"][0]["entry"].day, start)

        early = self.client.post(reverse("deposit_add")+MEHR, {"key":str(uuid4()), "unit":unit.pk,
                                 "amount":"1000", "bank_date":"1405/07/14"})
        self.assertContains(early, "این تاریخ پیش از تاریخ شروع حساب‌هاست.")
        self.add_deposit(unit=unit.pk, amount="1000", bank_date="1405/07/15")
        bill = {"utility":"gas", "method":"equal", "amount":"1000", "start":"1405/07/01",
                "participants":[unit.pk], "action":"preview"}
        invalid = self.client.post(reverse("bill_add")+MEHR, {**bill, "end":"1405/07/14"})
        self.assertIn("end", invalid.context["form"].errors)
        valid = self.client.post(reverse("bill_add")+MEHR, {**bill, "end":"1405/07/15"})
        self.assertEqual(valid.context["preview"][0]["share"], 1000)

        unit.people.create(name="ساکن", role="resident", start=jdatetime.date(1405, 7, 1).togregorian())
        proration = self.client.get(reverse("prorate_accounts", args=[unit.pk])+MEHR)
        self.assertEqual(proration.context["days"], "۱۶")

    def test_exact_report_range_carries_opening_and_includes_both_boundary_days(self):
        from .models import BillPayment, BillShare, UtilityBill

        def day(value):
            return jdatetime.date(1405, 7, value).togregorian()

        owner = self.unit.people.create(name="مالک گزارش", role="owner", start=day(1))
        resident = self.unit.people.create(name="ساکن گزارش", role="resident", start=day(1))
        self.client.post(reverse("allocate_accounts", args=[self.unit.pk])+MEHR,
                         {str(owner.pk):100, "reason":"سهم مالک"})
        for date_value, amount in [(5, 1000000), (10, 2000000), (20, 1000000), (21, 4000000)]:
            self.add_deposit(bank_date=f"1405/07/{date_value:02}", amount=str(amount),
                             unit=self.unit.pk, person=resident.pk)
        bill = UtilityBill.objects.create(utility="gas", supplier="شرکت گاز", start=day(1), end=day(20),
                                          amount=1500000, source="manual")
        BillShare.objects.create(bill=bill, unit=self.unit, amount=bill.amount, responsible_person=owner)
        BillPayment.objects.create(bill=bill, source="cash", paid_on=day(20), amount=bill.amount)
        window = {"month":"1405/07", "from_date":"۱۴۰۵/۰۷/۱۰", "to_date":"۱۴۰۵/۰۷/۲۰"}
        statement_url = reverse("unit_statement", args=[self.unit.pk])
        report = self.client.get(statement_url, window)
        self.assertContains(report, "چاپ")
        self.assertContains(report, "شرکت گاز")
        self.assertEqual((report.context["opening"], report.context["received"], report.context["closing"]),
                         (6000000, 3000000, 3000000))
        self.assertEqual([row["date"] for row in report.context["movements"]], [day(10), day(20)])
        accounts = self.client.get(reverse("unit_accounts", args=[self.unit.pk]), window).context["rows"]
        row = next(row for row in accounts if row["person"] == resident)
        self.assertEqual([move["balance"] for move in row["movements"]], [-3000000, -4000000])
        self.assertEqual(sum(row["closing_amount"] for row in accounts), report.context["closing"])
        cash = self.client.get(reverse("cash_dashboard"), window).context
        self.assertEqual((cash["opening"], cash["incoming"], cash["outgoing"], cash["closing"]),
                         (1000000, 3000000, 1500000, 2500000))
        groups = self.client.get(reverse("balance_report"), window).context["groups"]
        self.assertEqual([row["name"] for row in groups[0]["rows"]], [owner.name, "بدون انتساب"])
        self.assertEqual([(row["name"], row["amount"]) for row in groups[1]["rows"]], [(resident.name, 4000000)])
        invalid = self.client.get(statement_url, {**window, "to_date":"1405/07/09"})
        self.assertIn("to_date", invalid.context["range_form"].errors)
        self.assertIsNone(invalid.context.get("period"))

        settle = reverse("settle_month")+MEHR
        preview = self.client.get(settle)
        self.client.post(settle, {"action":"confirm", "preview_token":preview.context["preview_token"]})
        midmonth = self.client.get(statement_url, window)
        self.assertEqual(midmonth.context["closing"], 3000000)
        month_end = self.client.get(statement_url+MEHR)
        self.assertEqual(month_end.context["movements"][-1]["label"], "تعدیل تسویه")
        self.assertEqual(month_end.context["closing"], -4500000)
        spanning = self.client.get(statement_url, {**window, "from_date":"1405/07/30", "to_date":"1405/08/01"})
        self.assertEqual((spanning.context["opening"], spanning.context["due"], spanning.context["closing"]),
                         (-1000000, -3500000, -4500000))

    def test_expense_report_totals_and_payables_use_the_selected_cutoff(self):
        from .models import BillPayment, UtilityBill

        def day(value):
            return jdatetime.date(1405, 7, value).togregorian()

        def create_bill(category, end, amount, supplier):
            return UtilityBill.objects.create(utility=category, start=day(1), end=day(end), amount=amount,
                                              supplier=supplier, source="manual")

        previous = create_bill("gas", 2, 100000, "تأمین‌کننده الف")
        in_range = create_bill("gas", 15, 200000, "تأمین‌کننده الف")
        create_bill("water", 15, 50000, "")
        create_bill("gas", 21, 300000, "تأمین‌کننده ب")
        voided = create_bill("electricity", 10, 70000, "تأمین‌کننده ب")
        self.client.post(reverse("bill_void", args=[voided.pk]), {"action":"confirm", "reason":"تکراری"})
        BillPayment.objects.create(bill=previous, amount=30000, paid_on=day(20), source="manager")
        BillPayment.objects.create(bill=previous, amount=70000, paid_on=day(21), source="cash")
        BillPayment.objects.create(bill=in_range, amount=50000, paid_on=day(18), source="cash")

        params = {"month":"1405/07", "from_date":"1405/07/10", "to_date":"1405/07/20"}
        report = self.client.get(reverse("expense_report"), params)
        self.assertContains(report, "تأمین‌کننده الف")
        self.assertEqual(report.context["categories"], [("آب", 50000), ("گاز", 200000)])
        self.assertEqual(report.context["total_expenses"], 250000)
        self.assertEqual(dict(report.context["suppliers"]), {"تأمین‌کننده الف":220000, "ثبت نشده":50000})
        self.assertEqual(report.context["total_payables"], 270000)
        self.assertEqual([row["paid"] for row in report.context["payables"]], [30000, 50000, 0])

    def test_report_downloads_are_private_and_exports_preserve_data_types(self):
        from io import BytesIO
        from xml.etree import ElementTree
        from zipfile import ZipFile
        from django.test import Client
        from .models import UtilityBill

        params = {"month":"1405/07", "from_date":"1405/07/01", "to_date":"1405/07/15"}
        statement_url = reverse("unit_statement", args=[self.unit.pk])
        expense_url = reverse("expense_report")
        urls = [statement_url, expense_url, reverse("balance_report"), reverse("cash_dashboard"),
                reverse("unit_accounts", args=[self.unit.pk])]
        for url in urls:
            self.assertEqual(Client().get(url, {**params, "format":"xlsx"}).status_code, 302)

        payload = {"utility":"gas", "supplier":" =1+1 ", "amount":"12341",
                   "start":"1405/07/01", "end":"1405/07/15"}
        bill_url = reverse("bill_add")+MEHR
        preview = self.client.post(bill_url, {**payload, "action":"preview"})
        self.assertRedirects(self.client.post(bill_url, {**payload, "action":"confirm",
                             "preview_token":preview.context["preview_token"]}), "/"+MEHR)
        self.assertEqual(UtilityBill.objects.get().supplier, "=1+1")
        namespaces = {"x":"http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        for url in urls:
            response = self.client.get(url, {**params, "format":"xlsx"})
            self.assertIn(".xlsx", response["Content-Disposition"])
            with ZipFile(BytesIO(response.content)) as file:
                sheet = ElementTree.fromstring(file.read("xl/worksheets/sheet1.xml"))
                self.assertEqual(sheet.find(".//x:sheetView", namespaces).get("rightToLeft"), "1")
                if url == expense_url:
                    summary = sheet.find(".//x:c[@r='B5']/x:v", namespaces)
                    self.assertEqual(summary.text, "1234.1")
                    transactions = ElementTree.fromstring(file.read("xl/worksheets/sheet2.xml"))
                    self.assertFalse(transactions.findall(".//x:f", namespaces))
                    self.assertIn("=1+1", file.read("xl/sharedStrings.xml").decode())

        pdf = self.client.get(statement_url, {**params, "format":"pdf"})
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertIn(".pdf", pdf["Content-Disposition"])
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
