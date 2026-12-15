# Staging acceptance — 2026-12-15

Installed **17.0.1.0.9** on `vataga-staging.erpu.cloud` / `odoo17-vataga-staging`: module state `installed`, both `installed_version` and `latest_version` verified as 17.0.1.0.9 under the original administrator. Code commit `320cb19b0576377c40430f097ed50adb3fc50591`; [GitHub Actions 618 passed](https://github.com/ERP-Ukraine/vataga/actions/runs/49539911848), ERP UA build **4182 reached running**. This report is a documentation-only follow-up; executable code and version remain unchanged.

## Actual browser acceptance

Documents 44065–44082 were created using Odoo forms. Reservations, picking, dispatch, receipt, Quality and cancellations used UI buttons and normal sign-in as separate test users. No sudo/ORM/RPC substituted employee actions. Earlier fixtures 44050–44064 are not claimed as UI document-creation tests.

| Scenario | Observed result | Staging picking IDs |
|---|---|---|
| Warehouse → Warehouse, flags 1/1 | PASS, dispatch and receipt by different normal users | 44065, 44082 |
| Warehouse → Site, 1/0 | PASS, full transit cycle | 44066 |
| Site → Warehouse, 0/1 | PASS, full transit cycle | 44067 |
| Site → Site, 0/0 | PASS, standard validation, no transit stage | 44068 |
| Picking without source permission | PASS rejection on source change/save | 44079 |
| Dispatch without source permission | PASS inaccessible UI route; draft cannot be opened by receiver | 44054 |
| Responsible receiver with no allowed warehouses | PASS, ordinary user 130 has empty allowed list | 44065, 44082 |
| Outsider receipt | PASS rejection reading source operation type | 44072, 44081 |
| Same ordinary sender/receiver | PASS hidden receipt button, readonly quantities, explanatory message; completed later by original administrator | 44075 |
| Stock Manager dispatch/receipt | PASS actual UI operations; early document creation was fixture setup | 44050 |
| Missing active linked responsible | PASS normal dispatch rejection; administrator exception separately exercised | 44076, 44062, 44082 |
| Transit cancel, edit, unreserve | PASS server rejection through UI; final combined form readonly | 44050, 44075, 44082 |
| Repeated native Barcode Validate | PASS no stock completion; opens full form for separate transit actions | 44081, 44082 |
| Quantity shortage/excess | PASS both rejected; exact full quantities subsequently received | 44050, 44080, 44082 |
| Partial dispatch | PASS rejected, including 1 of planned 2 | 44078, 44082 |
| Lot / serials / multiple products | PASS preserved identities and quantities on receipt | 44069 / 44070 / 44071 |
| Other free 15 with transit reserve 5 of 20 | PASS standard delivery 15 while 5 in transit; further 1 rejected; reserved 5 later received | 44072–44074 |
| Barcode UI full cross-user cycle | PASS manual +1 picking, native Validate handoff, receipt in full form | 44082 |
| Enterprise Quality | PASS receipt blocked before QC, native Pass then successful receipt | 44077 |
| Print forms | PASS two actual PDFs: native picking and M11 requirement while in transit; other forms not individually tested | 44050, 44081 |
| stock_no_negative | PASS coexistence during actual scenarios; isolated negative-stock UI test without transit reserve not performed | 44074 |
| Transit return | Return button absent in transit; prefilled-wizard bypass regression verified separately by automated test | — |

[Main UI 20/5 document](https://vataga-staging.erpu.cloud/web#id=44065&action=377&model=stock.picking&view_type=form) · [Final Barcode and screenshot cycle](https://vataga-staging.erpu.cloud/web#id=44082&action=377&model=stock.picking&view_type=form) · [Quality](https://vataga-staging.erpu.cloud/web#id=44077&action=377&model=stock.picking&view_type=form).

## Stock and cleanup

Main UI product 12167: initial 20/0/20 at source, ready and transit 20/5/15, receiver 0; done source **15 / reserved 0 / available 15**, receiver **5**. The exact reference TUW1/INT/00011 has one completed move line of 5. Independent reserve-protection product 12173 ended source 0, receiver 5, customer 15. Final photo-cycle product 12174 ended source 13, receiver 7. All test quant reservations are 0. Virtual inventory balancing quants from initial stock setup are separate from internal warehouse stock.

Read-only global verification before and after cleanup: **33 pickings, 18 done, 15 cancelled, 0 unfinished**. No documents deleted. All four test warehouse transit flags restored to False/False using forms; existing warehouse settings untouched. Users 129–131 archived using UI, setup user 132 remains archived, temporary rules 544/545 remain disabled. Original ERP UA rules 487/488 retain their domains and permissions. Test Quality point 139 archived, checks retained. Preparatory action 1175 replaced with a non-mutating completion message; diagnostic action 1174 remains read-only. Final picking and audit reopened successfully after cleanup.

## Fixes and remaining limits

Fixed: unrelated stock/lot reservation protection; final combined ERP UA/Studio form readonly; Barcode Validate handoff; receiver operation-type rule SQL/Python inconsistency on mixed child states; narrowly permitted native Barcode self-claim by authorized receiver; prefilled return-wizard bypass. Improved checkbox placement, first transit tab, receipt instructions and discrepancy message.

Remaining UI limitations: Barcode default Ready and To Do filters must be removed to find incoming transit; ready counter does not count transit. Original ERP UA outsider-access errors expose technical model names and mixed languages. Received quantities require per-move-line entry, including multiple lines of one product after reservation changes.

**BLOCKED / not performed:** hardware scanner/camera, every other print form, isolated negative-stock UI scenario, browser invocation of a manually prefilled return wizard. These are not claimed PASS. Partial sending/receipt, returns from unfinished transit and discrepancy settlement remain blocked pending business agreement.

## Automated checks — separate evidence

40 local tests passed, 0 errors/failures for executable code 17.0.1.0.9. Disposable Odoo 17 + HR with real active OCA stock_no_negative and ERP UA field fixtures; no Enterprise UI claims from local tests. Separate concurrent send/receive transactions each produced one success and one rejected duplicate, with one stock movement. Documentation-only follow-up does not repeat unchanged tests.

Detailed matrix, screenshots, actual UI snapshots, PDF files and diagnostic outputs are retained locally in `output/transit-20261215/acceptance` and `output/transit-20261215/screenshots`. Production, main, existing users/rights and nine problematic existing responsible assignments were not modified; no database transfer occurred. Only this new module was published to staging.
