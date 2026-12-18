# 17.0.2.135 — restored database view validation

The ERP-UA server traceback supplied by the user identifies
`quality_alert_board_form`: its modifier reads `production_case_mo_id`, but
the field was only inserted by the later `production_case_alert_form` view.
On a database restored from production 17.0.2.24 that child does not yet
exist when the parent is updated. The parent now includes an unrestricted
invisible field. No modifier, decision, permission or Python business rule
was changed. The XML IDs and later child architecture remain intact.

The source audit covers 91 views in manifest order and 34 inline subviews:
root invisible/readonly/required/column_invisible/decorations, dynamic
context/domain expressions, and ancestor/previous sibling field providers.
Other source references absent from an individual extension are supplied
by native views or already loaded extensions (including unit identity,
deviation status and quarantine status). No additional confirmed missing
field provider was found. Source checks cannot prove XPath/group compatibility
with every Enterprise or Studio combined architecture.

Portable regression tests run without Odoo/DB:

```
python -m unittest discover -s extra-addons/quality_vataga/tests/portable -p test_board_view_dependencies.py -v
```

Tests include removal of the fix to reproduce the missing dependency,
parent-before-child manifest order, root modifier dependencies, inline
subview dependencies, and parsing all manifest XML/modifier/context/domain
expressions. Full Enterprise installation/update validation must be observed
on staging. Do not run TransactionCase/HttpCase on the shared database.

Publication target is staging1 only; main and production are excluded.

## Observed staging deployment

- Runtime commit: `c826cb4e7443c628c3195391513137048689685d`.
- [Actions654](https://github.com/ERP-Ukraine/vataga/actions/runs/50310071003),
  job155185789513: success.
- ERP-UA build4244: running at2026-12-18T13:59:08Z, native status poll14/60.
- Internal browser: `/web` redirects to a rendered `/web/login` page;
  the neutralized test database banner is visible. The former404 is gone.
- The previous authenticated staging session is no longer available after
  restore. No credentials/rights were changed. User login is required before
  verifying stored installed versions, combined view rendering and v14
  metadata. Those checks remain BLOCKED pending authentication, rather than
  being inferred from the successful build. No shared-db ORM test suite ran.
- Six portable tests PASS;105 Python and36 XML files parse; all33 manifest
  data paths exist. These counts include the new portable test file.
