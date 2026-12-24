# Purchase Vataga 1.5

Expected arrival is initialized using the native supplier calculation. Once
filled, both the order header and each existing line retain their own dates
through quantity, price, tax, discount, description, product, vendor, currency,
UoM, analytics, project, contract and deadline changes, line additions/removals
and confirmation. A line-date edit does not overwrite the header or other lines.

An explicit header-date edit retains Odoo's rescheduling of all accountable
lines. This applies consistently in the UI, ORM and native import. Explicit
line-date edits remain available. Native stock deadline propagation and
quantities remain in place; done/cancelled moves are not used as templates for
new quantity moves.
Resending the current header date is not a date edit: it preserves different
line dates, including when sent with quantity edits, other fields or new lines.
Mixed recordsets compare each order's current date before applying a real edit.
Dates explicitly supplied for individual lines in the same save take
precedence. This also keeps different initial supplier dates when the UI
saves an automatically initialized header together with several new lines.
New purchase copies initialize their destination dates normally; the source
dates remain unchanged and the initialized destination dates then stay fixed.

Version 1.4 price protection remains: quantity-only edits retain the current
unit price, including zero and simultaneous quantity/price edits. Actual
product/vendor/currency/UoM changes still use native price calculation, while
the initialized arrival date is retained. Repeating unchanged commercial
inputs in an import does not count as a replacement.

The only new stored field, `purchase.order.vataga_arrival_initialized`, is an
invisible technical Boolean that distinguishes an explicitly cleared header
from a header not filled yet. It has no UI/configuration or access groups.
Existing nonempty header dates are preserved even when the flag is false;
there is no backfill of historical dates, prices or business documents.

Upgrade the installed module from `17.0.1.4` to `17.0.1.5` (manifest `1.5`).
Test in staging first. Do not validate receipts or invoices merely to install
the update. Run TransactionCase tests only in an isolated database, never on
shared staging. The 1.4 regression tests remain, with the intentionally changed
date expectations for actual commercial-input replacements in 1.5.
