# Purchase Vataga 1.4

Quantity changes keep the current unit price, expected arrival, description
and discount. These four fields share Odoo's native compute method; their
dependencies exclude quantity and include product, purchase UoM, company,
vendor and order currency. Initial product selection and changes to those
commercial inputs still use the native supplier calculation and conversion.
Manual price/date edits remain available, including a price of zero and
simultaneous quantity/price edits. Amounts, taxes and stock quantities keep
their native computation and write methods. Repeating an unchanged product,
UoM, vendor or currency in an import does not count as a replacement.

For quantity edits on confirmed orders, extra stock moves reuse the dates of
the existing open move for that line and receipt. This also preserves a
manually scheduled or historical receipt whose date differs from the purchase
line deadline. Done/cancelled moves are excluded. Explicit date changes and
actual changes to the commercial inputs keep the native stock preparation.

There are no new fields, settings, access rights or historical-data migration.
Existing lines use the same dependencies immediately after the registry is
loaded. Historical values already overwritten before this release cannot be
reconstructed automatically.

Upgrade the installed `purchase_vataga` module from 1.3 to 1.4 (normalized Odoo
version `17.0.1.4`). Test on staging first. No stock receipt or invoice should
be validated merely to install this update. Do not run TransactionCase tests
on a shared database; `tests/test_purchase_terms.py` is for isolated databases.
