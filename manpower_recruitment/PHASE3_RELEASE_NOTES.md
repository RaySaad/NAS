# Historical notes — Phase 3 versions 3.0.0 and 3.0.1

For the current version, see [Release 3.1.0](RELEASE_3_1_0.md). The verification limitations below describe the earlier releases; current Odoo test results are documented in the 3.1.0 notes.

Version: 19.0.3.0.1. Baseline: manpower_recruitment_phase2_odoo19_v2.0.18.zip.

## 3.0.1 — Arabic messages and dialog layout

Corrected missing `odoo-python` markers in the translation catalogs. Odoo 19 requires this marker to load runtime translations; the previous release supplied the text but omitted the marker. Runtime calls now explicitly use the current Odoo environment language. Added Arabic model descriptions for Muqeem Import and Muqeem Import Line.

Saved standard warning messages now display in the viewing user's language, including English warnings saved by v3.0.0. The stored audit value is preserved. Long review notes and original report details use the full dialog width. Dates and passport numbers are isolated from surrounding RTL text so their character order remains intact.

To apply: replace the addon, restart all Odoo workers, upgrade Manpower Recruitment, and reload the browser to load the updated styles. Reopen the existing preview to see translated warnings. Newly posted system chatter messages use the active language; previously posted chatter remains in its original language because it is stored history. Do not delete or recreate imports for this fix.

Nine local catalog/display regression tests cover Odoo's runtime marker filter, existing English/Arabic warnings, blank and unknown notes, chatter text, placeholders, model descriptions and template markers. These checks do not replace live Odoo UI verification.

## What is included

Recruitment → Operations → Muqeem Imports provides upload, analysis, permanent row previews, HR confirmation, arrival confirmation, and employee creation or reuse. All 16 columns from the supplied Muqeem report are retained in the original attached workbook and each audit row. Incoming workers receive the operational Muqeem fields. Employees receive border number, arrival date, birth date, and missing passport/nationality values. Newly created recruitment employees have Recruitment Status = New.

The worker's MOFA name is preserved. Blank profession cells preserve existing job titles. Passport matching uses uppercase with spaces removed. Country matching uses installed English/Arabic translations and explicit aliases for common Muqeem country names, including بنجلاديش. Unrecognized nationalities require review, not a guessed match.

Names that differ produce a warning; confirming the batch accepts those warnings. Nationality, gender, border number, employee identity, cancelled/archived worker and company conflicts are blocked. Unknown passports never create incoming workers. Invalid or duplicate source rows remain visible as errors. Eligible rows can be confirmed while unresolved rows remain in Needs Review.

Manual arrival and imported arrival share a worker row lock and retain an existing employee link. Repeated imports reuse the linked employee. If an unlinked employee already has the exact passport number, confirmation is blocked for administrator reconciliation. Resolve that existing link through an administrator; the importer does not guess which employee to adopt.

Worker changes after preview require a refreshed review before applying. Uploaded files and audit rows cannot be changed or deleted after analysis. Use a new batch for a corrected workbook, or Refresh Matches after correcting worker data. Earlier error batches remain in the audit history.

## Installation on a test database

1. Back up the Odoo database and filestore.
2. Ensure `openpyxl` is installed in the Python environment used by Odoo. This dependency is declared in the module manifest.
3. Replace the existing `manpower_recruitment` addon with this folder, restart Odoo, and upgrade the existing Manpower Recruitment app. Do not uninstall it.
4. The importing user needs both Recruitment User and HR Officer. Employee actions honor existing HR access rights; no privileged employee creation bypass is added. Housing staff who confirm arrivals must already have appropriate employee creation rights.
5. Select the intended company before creating and confirming imports. Import batches and lines are company restricted. The baseline incoming-worker model remains shared across companies; this release does not redesign that existing data model.
6. For Arabic, upgrade translations with the module and check the Arabic UI before rollout.

## Verification performed locally

- Parsed the supplied real workbook: 4 data rows, all 16 expected columns, no row errors.
- Confirmed all four arrival dates read as 2026-09-06 and blank professions remain blank.
- Ten independent parser regression tests passed: valid input, Excel date cells, ambiguous dates, missing passports, duplicate identifiers, formulas, wrong headers, invalid files, date ordering and leading zero preservation.
- Python syntax, XML well-formedness, manifest paths and package integrity checked.
- Ninety new or reused Arabic translation terms checked, with exact field, selection, view and runtime message references.
- Existing MOFA code, views, Agency Master and RTL stylesheet preserved from v2.0.18.

## Required Odoo acceptance testing

An Odoo server was not available in the development workspace. Installation, database execution, concurrent transactions, and visual English/Arabic UI testing have not been executed. This is a test release, not a production-validated release.

The addon contains nine post-install integration tests. On an Odoo test instance run:

```text
odoo-bin -d TEST_DATABASE -u manpower_recruitment --test-enable --test-tags /manpower_recruitment --stop-after-init
```

Also verify the following in the interface:

1. Open a draft, upload the supplied report, and analyze. No worker or employee should change at this stage.
2. Confirm a matched pending worker: Arrived, one linked employee in New status, border/date/DOB copied, chatter recorded.
3. Confirm manual arrival first, then import: same employee retained and original arrival confirmer retained.
4. Import the same file again: no additional employees.
5. Check an unknown passport, nationality mismatch, name warning, cancelled worker and invalid date.
6. Change a worker after preview: first confirmation refreshes the preview and requests review.
7. Confirm that a recruitment user without HR Officer cannot analyze or confirm imports.
8. Check company isolation, English/Arabic labels, RTL status progression, readable review notes, file download and linked import history.
9. Re-test the existing MOFA importer, agency matching and chatter as upgrade regressions.

Phase 4 onboarding (medical, insurance, Iqama, SIM, bank, training and ready for marketing) is outside this release.

Odoo compatibility references: [Odoo 19 ORM](https://www.odoo.com/documentation/19.0/developer/reference/backend/orm.html), [Odoo 19 security](https://www.odoo.com/documentation/19.0/developer/reference/backend/security.html), and [Odoo 19 employee model](https://github.com/odoo/odoo/blob/19.0/addons/hr/models/hr_employee.py).
