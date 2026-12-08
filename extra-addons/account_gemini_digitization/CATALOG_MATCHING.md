# Catalog matching and durable refusal diagnostics

Version: 17.0.1.0.4. Supersedes the acceptance limitations recorded for 1.0.2
in MULTILINE_MATCHING.md.

Diagnostic version 1.0.3 was deployed before changing matching again. On staging
bill 238918 / attachment 65707, the real PDF returned HTTP 200 and two correct
rows: red/black terminals, 2000 each, 106.66 excluding 20% VAT. Parsing retained
both rows. Each discovered 140 candidates, with best score 0.393 by
weak_name_weighted_overlap. Both were not_found; application rejected them at
candidate_validation. Quantity and price passed; tax selection was not reached.
The protected source field retained this evidence after temporary-job cleanup.

The actual catalog titles are:

- Клема червона 120А + кришка RHT-FM6-EB-3037-120A-C-R
- Клема чорна 120А + кришка RHT-FM6-EB-3037-120A-C-B

They have vendor relationships with blank vendor titles/articles. Old discovery
discarded the shared generic type noun and reused transliterated scoring tokens
in SQL ilike against original Unicode names. The unique supplier words were
absent from the catalog names. Tests with these actual names reproduced discovery
failure; earlier exact-name fixtures did not represent the failing live catalog.

Supplementary discovery now uses original Unicode type words and physical
ratings within the current vendor's active purchasable catalog. Case variants
also support PostgreSQL collations without Cyrillic case folding. The constrained
vendor/type/rating family is not truncated, so siblings participate in ambiguity.
The new score requires vendor relationship, equal primary product type, equal
explicit colors, agreement on every OCR physical rating, no identity conflict
and no internal/modified-product penalty. Shared adjectives or accessory nouns
cannot establish the primary type. Equally specified models remain ambiguous.
Global confidence/gap thresholds and exact-article precedence are unchanged.
No purchase order or historical bill is required.

Bills/orders expose readonly gemini_last_diagnostic in the Gemini OCR diagnostics
tab. ORM field access and the tab require account.group_account_manager or
base.group_system, alongside normal source-document/company access. No new role
is granted. On refusal/partial application/exception it stores an allowlisted
snapshot: returned/parsed row counts, recognized row names and amounts, candidate
IDs/codes/scores/methods, match/assignment results, quantity/price checks, tax-check
stage/result and application rejection reasons. Candidate names are excluded
because unrelated service names can contain personal details. Bounds: 100 rows,
50 scored candidates per row, 1000 candidate IDs; truncation flags are explicit.

No raw requests/responses, prompts, PDF/binary data or credentials are retained
in this field. Known keys and credential patterns, URLs, emails, IBANs and long
binary-looking strings are redacted. Full success clears an old failure snapshot
and adds no diagnostic chatter. Temporary job/line cleanup is unchanged.

Final local verification: 45 Odoo database tests plus 11 standalone tests,
56 PASS / 0 FAIL. Coverage includes previous regressions, actual catalog names,
reverse/repeated rows, missing colors, same-color model ambiguity, noisy headers,
type/modified-product guards, matching without history, protected-field access,
redaction, persistence after cleanup, partial apply and tax rejections. All HTTP
requests are mocked. Local Odoo 17 Community uses the actual staging addon
dependencies; real Enterprise/ERP-UA browser acceptance remains a separate check.

Run the existing module test commands documented in MULTILINE_MATCHING.md.
Production, main, catalog records and working invoices/orders are outside scope.
