# Recruitment 19.0.4.1.0 — create a missing Main Visa from MOFA

## New workflow

1. Upload a MOFA PDF and click Parse PDF as before.
2. If the Main Visa already exists, it is linked by number. No new record is needed and its details are not overwritten.
3. If missing, click **Review Missing Main Visa**. This opens a saved Main Visa PDF review using the same file, with the detected visa header and authorized allocation quantities.
4. Check the visa number, establishment number, Hijri date, nationality, profession, mission and authorized quantity. Add missing missions if this PDF is filtered. Confirm **All Missions Included** only when you have the complete authorization, then confirm **Extracted Details Reviewed**.
5. Click **Create Main Visa & Match Allocations**. The system creates the visa and confirms its reviewed allocations, links it to the original MOFA import, matches every worker row and returns to that import.
6. Review workers/agencies and click **Import Workers** separately. Creating the Main Visa never imports workers automatically.

The existing Main Visa PDF Imports menu remains available. An incomplete or unsupported source PDF stops extraction; do not guess missing header/allocation details. Use a supported original PDF or the existing manual Main Visa workflow.

## Example: supplied Morocco PDF

Extracted visa: 1306141129; establishment: 7014711449; Hijri date: 25/11/1447; Morocco allocation: 4 workers. Available quantity 2 and issued-worker count 2 are not used as the authorized allocation.

## Duplicate and review safeguards

- Searches include archived Main Visas and reuse an existing exact visa number without overwriting it.
- Reopening the same unchanged review reuses it. A changed PDF starts a new review.
- Source-file/visa-number changes are checked again before creation.
- Incomplete-allocation confirmation blocks the MOFA creation action. Existing review/header/allocation validations remain in force.
- Creation actions lock the source/review records and serialize the new workflow by visa number; the existing database unique constraint remains the final duplicate safeguard. A concurrent manual/standalone creation may require retrying after the duplicate constraint rejects the second creation.
- No new access permissions are granted. Existing Recruitment permissions apply; existing chatter is retained on both review and import.

## Upgrade and testing

Replace manpower_recruitment, restart Odoo, and upgrade Manpower Recruitment in Apps. Do not uninstall. No Workforce addon update is required.

Your existing Morocco Main Visa will exercise the existing-record path; it should not be deleted just to test this feature. To test the missing-record path, use a separate test database where this visa is absent, or another genuine PDF whose Main Visa number is not already present.

Check both paths, Arabic labels, edited/incomplete allocations, returning to MOFA, and importing workers as a separate action. A created visa with 4 authorized places should not become an allocation of 2 merely because the PDF lists 2 issued workers.

## Validation

Offline tests passed for the real English Morocco header/allocation and an existing Arabic authorization (20 places). The Morocco worker parser and 104-/300-worker Arabic regression samples passed. Actual new action methods were exercised with ORM doubles for new/reused review, creation, existing-record reuse, missing completeness/review and stale source/number. Batch matching tests still pass.

Python syntax, manifest paths, import XML schema, fixed date widgets and Arabic PO/POT loading were checked. Existing Arabic translations are preserved and new workflow labels/messages are translated. Existing visa creation validations, unique-number constraint and ACLs are unchanged.

No local Odoo installation, service or database was modified. Database installation, actual transaction concurrency, permissions and browser workflow tests remain pending; offline doubles are not a substitute for those checks.
