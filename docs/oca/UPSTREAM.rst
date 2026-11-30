OCA Audit and Stock integration (Odoo 17)
=======================================

Vendored modules are unmodified snapshots of OCA branch 17.0, retrieved
2026-11-30. Only the two module directories are included.

* auditlog 17.0.1.1.1, AGPL-3:
  https://github.com/OCA/server-tools/tree/ecb2422e2b0bee9412c676f159f661fc8316c6e4/auditlog
* stock_no_negative 17.0.1.0.0, AGPL-3:
  https://github.com/OCA/stock-logistics-workflow/tree/01cf2d3068f784a068a5508bda8a097ccb7fae8e/stock_no_negative

Original authorship, README, translations, tests and license notices are
preserved. AGPL-3.0 license text is included alongside this document.

Installation
------------

Install ``oca_audit_stock_vataga`` through Apps. It installs both OCA modules
and the required base_automation/mrp dependencies. No existing business
module or inventory balance is modified. Only the three pilot audit rules
are created (if absent): product.template, mrp.bom, stock.move. They log
create/write/unlink in Full mode with reads disabled and deletion capture
enabled. Existing rules are deliberately left unchanged and require review.
No other model is enabled automatically.

Compatibility fix
-----------------

OCA/server-tools issue 3702 was reproduced on Odoo 17: an unrelated
base.automation create removed live audit wrappers while leaving their
class markers set. The integration module inspects the current origin
chain, clears only stale audit markers, and reinstalls subscribed audit
wrappers after the standard automation registration. It does not replace
automation actions, suppress errors, change permissions, or bypass stock
constraints. Repeated registration is tested to avoid duplicate logs.

https://github.com/OCA/server-tools/issues/3702

Privacy and audit scope
----------------------

Password/passwd, token, secret, credential, API key and private key field
names and binary fields are excluded from audit values in both log modes.
The pilot rules additionally exclude free text/HTML, messages, followers
and activities to reduce the chance of copying secrets in unstructured
content. Do not put credentials in business names or references: arbitrary
secret content cannot be inferred from a field name. Review custom fields
before expanding the audit scope. Existing Auditlog ACLs are preserved.

Known upstream limitations
-------------------------

* #3882 concerns empty values in Fast mode; pilot Full mode was tested.
  https://github.com/OCA/server-tools/pull/3882
* #3613 concerns archived products; Full archive/unlink is tested locally.
  https://github.com/OCA/server-tools/issues/3613
* #3410 / #3491 concern stored/related values. Tests and staging acceptance
  must cover actual computed fields; logging is not a backup of all fields.
* stock-logistics-workflow #1507 reports missing product/category flags in
  Enterprise. Verify the actual compiled forms and browser display.
  https://github.com/OCA/stock-logistics-workflow/issues/1507
* #1580 concerns untranslated error interpolation. Verify the installed UI
  language shows the product, location and lot rather than placeholders.
  https://github.com/OCA/stock-logistics-workflow/issues/1580

Stock semantics
---------------

Stockable products are protected per quant in internal AND transit
locations. Consumables are exempt. Product/category/location exceptions
are OR conditions. Category exceptions do not inherit to child categories.
Existing negative balances are not repaired. Even a receipt improving a
negative balance can be blocked if the resulting quant remains negative.
No exception or skip_negative_qty_check context is configured by this
integration. Under test_enable, OCA's own constraint requires context
test_stock_no_negative=True; the acceptance suite explicitly sets it.

Deployment and acceptance
-------------------------

Push only to staging. The existing Deploy to Staging workflow calls
deploy-erpu-saas.sh staging1 and waits for the ERPU build result. Installation
is a separate Apps operation. A green build does not establish acceptance.
Do not promote to main/production before staging UI, inventory, production,
quality, role, restart and performance checks are complete.

Audit search
------------

The integration adds Created/Updated/Deleted filters and a Logged Date
calendar filter to the existing Auditlog search. Upstream User/Model fields
and grouping remain available. No audit data or ACL is changed by this view.
