# Business Operations Manager: requirements and operational guide

This is a single-organization, single-currency reference application generated
from `business_operations_manager.json`. It connects purchasing, stock, sales
and payment recording. It is a bounded management application, not a complete
ERP or an accounting system.

| Capability | Reference contract |
| --- | --- |
| Catalogue and parties | Categories, products, customers, suppliers and multiple warehouses. |
| Stock | Whole units. One balance per product and warehouse. Only a posted receipt or sale changes a balance; every change posts a signed movement in the same transaction. |
| Purchases | Edit drafts and lines; receive all lines once into the selected warehouse; or cancel a draft. A received purchase cannot be reversed or edited. |
| Sales | Edit drafts and lines; confirm all lines once from the selected warehouse; or cancel a draft. Confirmed sales cannot be cancelled or edited. |
| Payments | Positive two-decimal amounts, partial or full, for exactly one received purchase or confirmed sale. Post a draft once; no overpayment, refund or reversal. Posted payments cannot be edited or deleted. |
| Reports | Monthly confirmed order value, monthly received purchase value, stock, customer and supplier outstanding, and movement history. |

The reference excludes tax, statutory accounting, double-entry bookkeeping,
payment gateways, partial delivery or receipt, batch/serial tracking, foreign
currency, manufacturing, payroll, external integrations and general upgrades
or downgrades. There is no independent opening-stock or adjustment shortcut;
receive a purchase to establish stock.

## Values and posting

Quantity is an integer number of units. Unit cost, unit price and payment
amount are exact Decimal values with two fractional digits; forms reject extra
fractional digits. A line value is whole units multiplied by its two-place price,
so its monetary value has two fractional digits without an intermediate float.
General calculated values display to four places using Decimal ROUND_HALF_UP.
Document value is the sum of line values, paid amount is the sum of posted
payments, and outstanding is the difference. These are calculated on read;
posting checks the unfiltered authoritative records under a document claim.

An authorized user creates a purchase and adds lines, then selects Receive.
A successful receipt updates its state, warehouse balance, movement records
and transition audit atomically. A sale uses Confirm and consumes only its
selected warehouse. Empty documents, invalid lines or insufficient stock fail
without partial effects. Competing operations may need a retry when SQLite is
busy. After posting, lines, warehouse and document details cannot be changed
through the generated screens or admin. Direct unrestricted ORM or database
access can bypass Python workflow and access checks.

A payment starts as a draft; select exactly one document and Post. Supplier
payments refer to received purchases and customer payments to confirmed sales.
The payment date is entered by the user; there is no gateway. The reference
uses the purchase date or order date on its corresponding inventory movement.

## Roles and record access

The application uses shared organization-wide records rather than creator
ownership. Application roles are Django Groups; group membership is distinct
from Django superuser status. Ordinary signups receive no application group.
A superuser bypasses group checks but cannot directly edit system-managed
balances or movements through generated screens or admin.

| Application group | Master data | Purchases | Sales | Payments and reports |
| --- | --- | --- | --- | --- |
| admin | Manage all | Draft, receive, cancel | Draft, confirm, cancel | Record and read all |
| manager | Manage all | Draft, receive, cancel | Draft, confirm, cancel | Record and read all |
| purchasing | Read catalogue and warehouses; manage suppliers | Draft, receive, cancel | No document access | Read shared payments and purchasing reports |
| sales | Read catalogue and warehouses; manage customers | No document access | Draft, confirm, cancel | Read shared payments and sales reports |
| inventory | Manage product and warehouse records; read catalogue and parties | Read and receive | Read and confirm | Read stock and movements; no payment access |
| accountant | Read masters and documents | Read | Read | Create and post payments; read financial and stock reports |

The purchasing and sales groups can read the shared Payment list, including
both payment directions. Their document and report access remains restricted
as shown. In the generated role table, create/update letters on system-managed
balances and movements authorize the declared actions; they do not allow
ordinary direct editing. Inventory's receive and confirm permissions are
separate from permission to edit drafts.

For the source application run `python manage.py migrate`,
`python manage.py setup_roles`, and `python manage.py createsuperuser` in a new
installation. Sign in as that superuser, open Django administration, create
users or review signups, and assign only the required application Groups.
A user must have staff status to enter Django administration; application Group
membership alone does not grant that status. The Windows launcher creates the
first administrator interactively on first launch. No example users, passwords
or business records are included.

## Report definitions and limits

Confirmed sales are grouped by order date and show document value, not cash
received. Received purchases are grouped by purchase date and show document
value, not cash paid. Outstanding reports show posted-document value, posted
payments and their difference; they include settled documents with a zero
balance. Stock rows show product and warehouse. Movement rows show the document
date, product, warehouse, signed change and source. Related values and
calculated displays respect the viewer's read scope. List reports show at most
100 records and indicate truncation; aggregate reports reject inputs above
1,000 matching documents rather than return a partial total. A single posting
is limited to 100 lines and a document to 1,000 posted payments.

## Capability and acceptance status

The reusable generator implements composite uniqueness, exactly-one foreign
keys, system-managed entities, optional post-start document locking,
role-authorized actions, keyed collection adjustments with event creation,
serialized document allocations, filtered related calculations and bounded
list reports. AppForge's database-design projection is derived from the same
validated AppSpec. Direct ORM/database access is outside the generated action
boundary. The existing general specification and architecture documents have
not yet been updated to include these newer extensions.

Acceptance requires a disposable generated database and the connected journey:
receive ten units into warehouse A; sell three from A; verify A has seven,
warehouse B remains unchanged and movements match; partially pay and settle
the sale; reject an overpayment; record a supplier payment; and verify reports.
Separate-connection file-backed SQLite tests cover competing stock consumption
and payment submissions. PostgreSQL concurrency, clean-machine behavior and
enforced-offline execution require separate verification.
