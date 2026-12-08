# Multiline product identity matching

Version: 17.0.1.0.2. Based on origin/staging
72c653471fe3c9a5ccca6675a842cd3b1fc34ae6.

## Reproduced causes

The issue is candidate identity ambiguity, not a parser limit of one row.
With red and black 120 A terminal products in the catalog, the original strict
matcher assigns both candidates score 1.0 for either recognized color.
Color has weight 0.10 and is excluded from meaningful weighted name tokens.
Shared descriptive words/phrases saturate the weighted score; subsequent
similarity, text and vendor boosts reinforce it. There is no final color veto.
The older text normalization also transliterates Cyrillic lookalikes before
looking up color words, so it cannot reliably enforce Ukrainian color identity.
The unchanged 0.05 best-candidate gap then correctly rejects the tied scores.
A bundle whose title contains the individual product name can also score 1.0;
the former bundle warning does not constrain its score.

The full-document assignment separately assumes each product may occur only
once. It loses legitimate repeated rows and can select an ambiguous runner-up
after removing a product already selected for another row. Product identity is
reusable; an existing invoice/order line in partial mode is not reusable.

## Change

After all strict scoring sources and boosts, conflicting explicit colors,
individual/bundle identity, dimensions, physical ratings or name models cap a
non-authoritative candidate below the existing candidate threshold. Color
comparison preserves Unicode and uses row-local names and catalog names, not
free-form OCR notes or historical aliases. Existing exact supplier articles,
default codes and barcodes retain their precedence. Existing global thresholds
are unchanged. History remains supporting evidence and cannot erase a catalog
variant conflict.

Each full-document row is selected against its complete candidate list. Another
row cannot remove its runner-up or consume its correct product. All candidates
must still pass the existing confidence and gap checks. Duplicate OCR rows stay
separate and can share a confidently identified product. Partial invoice/order
assignment keeps its existing one-to-one business-line safety checks.

The parser, Gemini prompt/client, candidate queries, tax logic and application
logic are unchanged. The parser creates one record per response row; application
only merges rows when explicitly instructed by its existing merge action.

## Validation

Tests use synthetic catalog records and a mocked GeminiClient.recognize return
value based on the supplied document rows. requests.post is blocked in all new
database tests. No real documents are sent to Gemini and no existing business
documents are modified.

Database: new isolated PostgreSQL 18 cluster; Odoo 17 Community source with the
actual staging addon and its actual account_vataga, analytic_vataga and
purchase_vataga dependencies. This is not an Enterprise/ERP-UA staging acceptance
test. Diagnostic test fixtures also now use valid company names under
account_vataga and run post-install as required by AccountTestInvoicingCommon.

On the original matcher, the final 23-test regression suite reports 14 failures,
0 errors (including failing characteristic subcases). With the fix, all 23
matching/integration tests and all 8 existing database diagnostic tests pass.
All 11 existing standalone diagnostic tests also pass: **42 PASS, 0 FAIL**.

| Scenario | Coverage |
| --- | --- |
| A | Single red row with both colors and a kit in the catalog |
| B | Red/black rows, real candidate queries and strict scores |
| C | Black/red reverse order |
| D | Bundle excluded from individual rows |
| E | Missing color remains ambiguous and creates no invoice line |
| F | Repeated red rows survive matching and application as separate lines |
| G | Three rows, including another product |
| H | Exact internal/vendor articles, rephrasing, vendor bill history, conflicting history, unchanged gap thresholds, partial invoice/order updates, full purchase application, automatic pipeline, VAT guards and existing failure rollback/diagnostics |

The fixture matching invoice 1379 produces two invoice lines of 2000 each at
106.66 excluding VAT: untaxed 426640.00, VAT 85328.00, total 511968.00.
The converter fixture matching invoice 2611720 preserves two rows at quantities
270/470 with tax-included prices 1549.90/1475.01 and total 1111727.70.

Run database tests:

```sh
odoo -d disposable-test-db -u account_gemini_digitization --test-enable --stop-after-init --test-tags /account_gemini_digitization
```

Run standalone diagnostics:

```sh
python -B extra-addons/account_gemini_digitization/tests/test_staging_diagnostics.py -v
```

## External acceptance still required

Three external checks remain BLOCKED by unavailable session access/evidence:

1. Replay the actual historical Gemini response for invoice 1379. Its raw
   response was not supplied; the mocked extraction does not validate Gemini's
   real PDF recognition.
2. Verify actual records 3454/3455/5078, supplier 4840 and P16288 using read-only
   staging diagnostics. Synthetic record IDs do not prove the live catalog.
3. Validate Enterprise/ERP-UA behavior on staging after module upgrade, without
   modifying working invoices, orders or products. A deployment job result alone
   does not establish this acceptance.

Production and main are outside this change.
