# Manpower Recruitment 3.3.0

## Create Main Visas from MOFA authorization PDFs

Operations > Main Visa PDF Imports > New:

1. Upload the original text PDF printed from the MOFA Visa Details organization page.
2. Click Analyze PDF. The header and profession-allocation table appear for review; no Main Visa or workers are created yet.
3. Review Main Visa number, establishment number (700), Hijri/Gregorian issue date, country, profession, issuing mission and allocated quantity. Select missing country mappings manually. Save corrections as needed.
4. Check All Missions Included only if the reviewed lines cover the entire Main Visa authorization. Mission-filtered PDFs may show only part of the authorization. Leaving it unchecked creates a Main Visa whose allocations still need review and completion before worker imports.
5. Check Extracted Details Reviewed, then Create Main Visa.

The source PDF is attached to the created visa. Issuance date sets the normal two-Gregorian-year expiry, editable afterward for exceptions. The authorization table's Number of Persons is used, not Remaining Number. No gender, religion or agency is inferred from the profession. No incoming workers or employees are created by this import.

The supplied document was verified as Main Visa 1306347781, establishment 7005883074, Hijri 20/03/1448 / Gregorian 02/09/2026, allocation 20 Philippine support workers through Manila, default expiry 02/09/2028. This printed document is filtered to Manila; the software does not assume it represents every mission.

Existing Main Visa numbers are blocked, including archived visas. The Existing Main Visa link is shown in the preview; existing allocations are not merged or overwritten. Repeating Create on a completed import opens the original result. Completed imports and their allocation previews are immutable. Source PDF replacement requires a new import after analysis.

## Scope

Text PDFs with the recognized MOFA authorization layout are supported. Screenshots, scans, encrypted PDFs and unsupported layouts are rejected with a clear message; this release does not add OCR. File limit is 10 MB and 100 pages. Unknown nationality text requires explicit country selection. All custom dates continue using DD/MM/YYYY and timestamps retain time.

The existing MOFA PDF Imports menu continues to import individual issued worker visas into an existing Main Visa. Main Visa PDF Imports is the separate authorization-creation step.

## Installation and validation

Replace the addon folder, restart Odoo, upgrade Manpower Recruitment and refresh the browser. No extra Python dependency is needed; the existing bundled PDF reader is reused.

41 tests passed in an isolated Odoo 19 Enterprise database, covering both new imports and the previous allocation, Muqeem, contract and expiry workflows. The supplied two-page PDF was also run through analyze, review and creation in a rolled-back QA transaction, validating header values, country mapping, quantity, dates, attached source and no worker creation. Syntax, XML, translations, all 37 custom date-view occurrences and ZIP integrity were checked. Browser visual verification was not performed. Production data and the installed addon were not changed.
