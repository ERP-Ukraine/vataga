# Version 17.0.1.0.14 — staging work in progress

The target is staging only. No main/production publication is authorized.
The runtime is still 17.0.1.0.13 while the metadata preflight is prepared.

## Environment preflight

On 2026-12-18 the established staging URL returned `404 page not found` in
the authorized internal-browser session. Actions #649 succeeded at staging
commit `3f52260b8701436edb21fc37ebcff64501ea7456`; its ERP-UA log reported
build 4224 running. This historical build result does not establish current
application availability. No foreign workflow was retried.

`scripts/v14_staging_metadata.py` is a read-only server-action script to
verify the actual field contracts before implementing the new indicators.
It must be run on staging, using an existing dedicated TEST action. It
returns metadata through UserError and makes no business-record changes.
Do not substitute staging metadata for production metadata.

## Acceptance status

All six v14 feature groups are pending implementation. Browser/runtime
acceptance and the full request-to-RFQ flow are BLOCKED while staging is
unavailable. Earlier-version PASS results are not v14 acceptance results.
The isolated licensed Enterprise test environment remains unavailable;
do not run TransactionCase/HttpCase against the shared staging database.
