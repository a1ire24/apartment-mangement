# Building charge and expense management

This is the consolidated specification for the building-management web app. It incorporates the original project scope and the expanded version-one requirements from `REQUIREMENTS.md`. Each section gives the agreed behavior and records where the application currently differs.

## Purpose and scope

The building manager records expenses and payments, explains each unit's share, and shares statements with residents. Version one serves the manager of a single building. The interface is Persian and right-to-left, works in mobile and desktop browsers, and uses Solar Hijri dates and tomans for display. The app runs online and stores records on the server so the manager can use a replacement device.

Version one excludes resident sign-in and receipt submission, public registration, bank and payment gateway integrations, meter reading and main-meter discrepancy calculations, offline use, and custom formula expressions. Commercial rollout to multiple buildings can be evaluated after experience with the first building. Parking and storage are conditional on whether they affect the building's cost allocation.

## Building, units, and accountable people

- A unit has a number, floor, floor area, headcount, and occupancy status. The manager records the name, contact number, and effective dates of each owner and resident, preserving past relationships.
- Each owner, former resident, and current resident has a separate account. For each expense, the manager identifies whether the owner or resident is responsible. The unit statement breaks down the respective accounts.
- When a resident moves, the app proposes a day-based split for the owner and the outgoing and incoming residents. The manager can revise and confirm it.

**Current application.** The Shora building is configured with four units. Unit numbers, dated occupancy periods and headcounts, and dated owner and resident records with optional phone numbers are supported. The manager can enter floor area for cost allocation. Floor number and a separately recorded occupancy status are pending. The manager can assign opening balances and monthly obligations by percentage or use the day-based proposal for a selected month. The proposal counts the start date and excludes the end date. A day without a resident goes to the owner active on that date. Days with neither person stay unassigned. The manager can adjust the day weights and review the amounts before confirming. Responsibility is assigned at the monthly unit-account level. Responsibility for individual expenses is pending.

## Starting accounts

The manager chooses a starting date, records each opening debit or credit with a description and identifies the person to whom it belongs. Record the opening cash balance separately and continue the ledger from the starting date. Pre-start transaction reconstruction is optional.

**Current application.** The start is selected at Solar Hijri month granularity. Opening debt, credit, or a zero balance is entered per unit in tomans. The manager can allocate opening amounts to people with a recorded reason. Amounts without sufficient attribution stay in an unassigned account. Corrections to the unit's opening balance require a reason. The manager can enter and revise the opening cash balance separately from opening receivables.

## Expenses and cost allocation

The manager can define expense categories such as water, electricity, gas, cleaning, and repairs. Each expense identifies the units included and the allocation method. The available methods are equal division, floor area, number of occupants, manually entered consumption, and a manually entered amount per unit. Preset methods can be combined by percentage, with weights totaling 100%. For example, 30% can be equal and 70% based on headcount.

Each rule determines the treatment of vacant units. A vacant unit can owe its full cleaning share and have zero weight for headcount-based water. Consumption can be entered directly for each unit. Before confirmation, show every share, the inputs and method used, and the rounding calculation. Final amounts use whole tomans, and a deterministic remainder rule ensures the shares add up to the expense total.

**Current application.** In addition to water, electricity, and gas, the manager can create expense types such as cleaning and repairs. Each expense has a selected set of units and one method or a percentage mix. The supported methods are equal, floor area, headcount on the last covered day, occupant-days, manually entered consumption, and fixed manual shares. Water defaults to occupant-days and electricity and gas default to equal division. Percentages must total 100%, and the manual amounts must total the manual component's budget.

The form accepts rials and allocates new expenses in whole tomans. Historically recorded bills with fractional toman amounts can still be edited at rial precision. The preview shows shares and the basis used for each component. The component budgets and weighted shares are rounded down, then leftover currency units go to the largest fractional remainders. Ties among units are broken by ascending unit number. The confirmed configuration, inputs, and component shares are retained in the expense version. Changing floor area or occupancy leaves finalized shares intact, including shares from imported water bills. To apply new inputs, the manager reviews and confirms an expense correction.

## Monthly advance charge and settlement

- Record the advance charge, actual expenses, and receipts as separate events. The manager can confirm a shared monthly advance and correct it before settlement.
- Where an advance was charged, record only the difference between the actual unit cost and the advance at settlement. Review the calculation before settling the month. Opening balance plus the advance, the settlement adjustment and any posted corrections, less confirmed receipts, gives the closing balance. Positive balances are debts and negative balances are credits.
- Carry each closing balance to the next month. If an expense arrives for a settled period, post a correction in an open period and reference the original period.

**Current application.** Settlement previews and recorded per-unit adjustments are available. Confirming a settlement preserves the advance, actual cost, and adjustment used for each unit. In months with no advance or settlement, existing bills contribute directly to the balance. A later bill change affecting a settled month produces a separate correction in the first eligible open month, beginning with the current month or the month after the original settlement, whichever is later.

## Expense payment and building cash

Recording and allocating an expense is independent of paying it. Track the date recorded, the expense period, and each payment date. A bill can be unpaid or partially paid, and the outstanding amount is visible. Attribute a late bill to its original period and apply the settlement rules above.

Version one has a single building cash account. Receipts from units increase it and payments from it reduce it. Its opening balance and movements are separate from owners' and residents' balances. A bill paid personally by the manager or an owner creates a payable to that person. Allocate the expense once. Reimbursements reduce the payable and cash balance without creating another expense or charge to units.

**Current application.** Bills have a service period and their shares are booked by the period end date. The cash ledger uses confirmed unit receipts on their bank dates and records full or partial bill payments on their payment dates. Bill payment history shows amounts paid and the unpaid balance. Voiding a bill preserves disbursements already made. Personal bill payments can be attributed to the manager or a named owner. They reduce the bill amount due and create a payable without a cash outflow. Full or partial cash reimbursements reduce the payable and appear in the cash ledger on their payment date. New expenses record their final confirmation timestamp separately from the service period and payment dates. Editing preserves that timestamp. Imported bills without a known recording date display it as unknown.

## Receipts and reconciliation

1. After observing a bank deposit, the manager manually records its bank date and exact amount. A tracking number is optional.
2. An unidentified deposit stays pending and contributes nothing to any balance. Match it to the resident's receipt and confirm the same row, or confirm on entry when the match is already known. Store the confirmation date separately and use the bank date for the report. A late confirmation updates that month and subsequent opening balances.
3. Choose the owner, former resident, or current resident account. The current resident is the default for a fresh matched deposit when one is known. A payment must stay with its assigned person. Old entries with no known person remain unassigned until the manager attributes them.
4. Partial receipts and excess payments reduce debt or create credit in that person's account. Within the selected account, the intended allocation is oldest debt first. The current ledger tracks net balances at account level, with explicit allocation to individual debt items pending.
5. Record a reason for changes to the assigned account, amount, or bank date, and for voiding duplicate entries. Corrections affect the relevant parties and months. Voided entries remain in history and are excluded from balances.

## Drafts, finalization, and audit history

Expenses and their allocations can be edited in draft and reviewed before finalization. A finalized calculation retains the formula, inputs, and shares used. Changes to floor area, headcount, or formula should leave finalized results intact. Any correction to a final amount or a settled period has a reason and a preserved history.

**Current application.** New and edited bills require confirmation of a preview. Bill voiding records a reason and timestamp and retains original shares in history. Settlements preserve posted results and capture later expense changes as adjustments. An incomplete new expense can be saved as a draft and reopened from the draft list. It affects balances only after the manager reviews the shares and confirms the expense. Each finalized expense has a history of recorded versions. Corrections require a reason and a confirmed preview. Each new version preserves its category, period, amount, affected units, and available calculation inputs and shares. Voiding also records a version and reason. Older expenses have a baseline of the data available when history tracking began. Missing historical calculation inputs and earlier versions cannot be recovered from that baseline. Person allocations and deposit corrections retain change records.

## Reports and exports

For a selectable date range, provide the following:

1. Unit statements showing each person's movements and debit or credit balance.
2. A list of debtors and creditors.
3. The building cash ledger.
4. Expenses and outstanding building payables.

Show the source and calculation of each share. Provide print-ready statements, PDF statements, and tabular export for Excel.

**Current application.** The manager can choose a month, inspect per-unit totals and separate person balances, expand the utility bill history, and open the pending-deposit list from its count and total. Unit reports include opening balance, advance charge, bill share, settlement or correction where applicable, confirmed receipts, and closing balance. Copyable statements identify the unit, report month and preparation date, and include the person breakdown when accounts are configured. The separate cash report shows the opening and closing balances, receipts, bill payments, and a running balance for the selected month. Selectable date ranges, dedicated debtor and creditor lists, a consolidated report for supplier payables, printable statement layouts, PDF statements, and Excel export are pending.

## Access, technology, and operations

- Access is limited to a pre-provisioned manager account. Daily automated backups and a tested recovery process are version-one requirements.
- The approved stack is Django, SQLite on persistent server storage, and server-rendered Django templates.
- The manager can sign in with the configured username and password. A designated phone can also use an SMS one-time code when the provider is configured.
- The current deployment is local. Production hosting, backup automation, retention, and the recovery procedure still need to be established. See [README.md](README.md) for runtime configuration.
- The Shora data available locally includes four units, 26 historical water, electricity, and gas bills from the supplied workbook, and four initial occupancy records. Person attribution requires actual owner and resident details.

## Acceptance examples

### Unit 4 deposit reconciliation

Start in Mehr 1405 with 200,000 tomans of opening debt for Unit 4 and confirm a 500,000-toman advance for that month.

| Event | Expected result |
| --- | --- |
| Record a pending deposit of 8,000,000 rials dated 28 Mehr. | Unit 4 owes 700,000 tomans. Mehr shows one pending deposit totaling 800,000 tomans. |
| Confirm the same bank row for Unit 4 on 2 Aban. | The bank date stays 28 Mehr. The confirmation date is 2 Aban. The deposit leaves the pending list. |
| Copy the Mehr statement on 2 Aban before settlement. | The statement shows Unit 4, Mehr 1405, 200,000 tomans opening debt, a 500,000-toman advance, 800,000 tomans received, 100,000 tomans closing credit, and 2 Aban 1405 as its preparation date. |
| Open Aban. | Opening credit is 100,000 tomans. Aban receipts exclude the Mehr deposit. |

### Advance charge settlement

For a unit with zero opening balance, charge and receive 2,000,000 tomans. Enter actual costs of 1,700,000 tomans. Before settlement the unit is balanced. At settlement post an adjustment of −300,000 tomans. The closing balance and the next month's opening balance both show 300,000 tomans in credit.

### Independent accounts and move-out allocation

Confirm a payment for the current resident while the owner and former resident have debts. Only the current resident's account changes.

For a 30-day month with a 900,000-toman obligation, the former resident has 10 days, the incoming resident has 15, and five vacant days are allocated to the owner. The proposed amounts are 300,000, 450,000, and 150,000 tomans respectively. If the manager revises the owner's weight to four days and the former resident's to 11, the confirmed shares are 120,000 tomans for the owner, 330,000 for the former resident, and 450,000 for the incoming resident.
