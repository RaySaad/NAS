# Manpower Recruitment 19.0.4.0.1 — MOFA Morocco import correction

## Problem and changes

The supplied English-language MOFA PDF contains Arabic worker names in an eight-column issued-visa table. The old parser did not recognize that layout and fell back to Latin-name heuristics. It detected one worker and could join agency text from one row to identifiers from the next row.

- Added an English issued-table parser preserving content-stream row boundaries and Arabic worker names. It keeps the agency in its separate column and extracts nationality, profession and issuing mission.
- Recognized English layouts with incomplete identities or identifier counts now stop with an error instead of falling back to cross-row name guesses.
- Added Morocco nationality aliases. For Morocco allocations only, Morocco/المغرب and Rabat/الرباط are treated as equivalent mission labels because this authorization uses the country label while the issued table uses Rabat.
- Match Allocations continues processing every line together. Nationality and profession must match, and exactly one allocation must qualify. Ambiguous matches still require review.
- Version increased from 19.0.4.0.0 to 19.0.4.0.1.

The PDF's Latin names are in its Delegated Agency column. Worker names are retained from its Full Name column, in Arabic. Existing agency selection/review behavior is unchanged.

## Checks performed

Offline, without connecting to or modifying Odoo:

- The supplied Morocco PDF produces two complete workers with the correct name/passport/visa/date/agency pairings and allocation metadata.
- The actual `_parse_pdf` orchestration returns main visa 1306141129 and both correct workers.
- Missing passport, worker-name cell and nationality cases are rejected.
- Existing 104-worker and 300-worker Arabic PDF samples produce exactly the same rows as the previous parser, with unique visas.
- The actual batch-matching method was exercised with recordset doubles for 300 rows: all unambiguous Morocco allocations matched in one call; duplicate allocations and wrong-profession cases remained unapproved. Other mission/country combinations are not broadly equated.
- Python syntax, manifest file paths, XML structure and date-widget checks passed; ZIP integrity verified.

No live database installation, ORM import, access-rights or browser test was performed. This patch supports the observed English table layout; unfamiliar or incomplete layouts may still require a parser update.

## What is preserved

All files from the v4.0.0 release are preserved except the version manifest, table parser and allocation matcher. Arabic translations, onboarding, employee creation, payroll integrations, date widgets and existing views are unchanged. This is a Recruitment addon update, not a Workforce addon update.

## Upgrade and retry this test

1. Replace the `manpower_recruitment` folder with the folder in this ZIP.
2. Restart Odoo and upgrade **Manpower Recruitment** in Apps. Do not uninstall it.
3. Keep your existing Main Visa and its reviewed allocations.
4. Create a NEW MOFA PDF Import for `morocco visa.pdf`, then click **Parse PDF**. Leave the earlier incorrect preview unimported.
5. Confirm Detected Workers is **2**. Expected rows:
   - مريم الفراسي — passport WQ4816878 — visa 6173505177 — date 16/09/2026.
   - إيمان عشعاش — passport JN5495740 — visa 6166879826 — date 04/06/2026.
6. Parsing automatically invokes allocation matching. If allocations were added or changed afterward, click **Match Allocations** once for the whole batch. With the confirmed Morocco allocation, matching profession and Morocco/Rabat mission, both rows should receive the allocation and Allocation Reviewed automatically.
7. Review the agency choices, worker identities and matched allocations, then click **Import Workers** once for the batch.

If an earlier incorrect batch was already imported, this patch does not automatically repair existing worker identities. Review those records before importing again.
