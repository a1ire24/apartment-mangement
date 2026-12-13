# Building charge management

## Purpose and access

The building manager reconciles bank deposits on a phone and closes each month from a single table. Accounts belong to apartment numbers. The manager copies each unit's statement into their preferred messenger. Version one covers charges, deposits and balances. Expense tracking is outside its scope.

The app is Persian, right-to-left and mobile-friendly. Only the designated manager can sign in with an SMS one-time code. Records live on the server and remain accessible after changing phones. Recording payments requires an internet connection.

## Opening balances and monthly charges

The manager chooses a Solar Hijri starting month and enters each unit's balance at the end of the preceding month in tomans, marking it as debt, settled or credit. At the start of each month the manager confirms one common charge in tomans. Apply it once to every unit. A correction to that month's charge applies to every unit.

## Deposit reconciliation

1. Manually record the bank date and exact amount in rials. A tracking number is optional.
2. Keep an unidentified deposit pending and exclude it from every unit's balance.
3. After matching a resident's receipt to the bank entry, confirm the same row for the relevant unit. Store the confirmation date separately. A deposit already matched at entry can be confirmed immediately.
4. Use the bank date to determine the reporting month. Late confirmation updates the original month and subsequent opening balances.

## Accounting and corrections

Payments settle the oldest debt first. Partial payments reduce the outstanding amount and excess credit carries forward. With debt positive, the closing balance equals opening balance plus the month's charge minus confirmed payments with bank dates in that month.

Record a reason for opening-balance corrections, reassignment, bank-date or amount corrections and voiding a duplicate. Exclude voided entries from calculations. Reassignment updates both units. Date corrections can move a payment between reporting months. Recalculate affected reports and subsequent balances.

## Monthly report

Show each unit's opening balance, monthly charge, confirmed payments and closing balance. Label balances as debt, settled or credit. Above the table, show a tappable count and total of pending deposits for the selected month, linking to the relevant rows.

Generate each copyable statement from current data. Include the unit number, report month, four amounts and preparation date. Only include that unit's confirmed payments. Use Solar Hijri dates and store integer rials. Enter charges and opening balances in tomans. Display tomans with decimals only when needed (1,005 rials is 100.5 tomans).

## Acceptance test — Unit 4

Start in Mehr 1405. Unit 4 owes 200,000 tomans at opening. Confirm a common charge of 500,000 tomans for Mehr.

| Event | Expected result |
| --- | --- |
| Enter an unidentified deposit of 8,000,000 rials dated 28 Mehr. | Unit 4 still owes 700,000 tomans. Mehr shows one pending deposit totaling 800,000 tomans. |
| Match the receipt on 2 Aban and confirm the same row for Unit 4. | The bank date stays 28 Mehr, confirmation is dated 2 Aban, and the deposit leaves the pending list. |
| Copy the Mehr statement on 2 Aban. | The statement names Unit 4 and Mehr 1405. It shows opening debt of 200,000, a charge of 500,000, payments of 800,000 and closing credit of 100,000 tomans. Its preparation date is 2 Aban 1405. |
| Open Aban. | Opening credit is 100,000 tomans. The Mehr payment is not counted again in Aban. |

## Approved stack

Django, SQLite on persistent server storage, and server-rendered Django templates.
