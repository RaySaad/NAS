# Manpower Recruitment 3.1.0

This release extends the tested 3.0.1 module for mixed-nationality Main Visas and linked Hijri/Gregorian issue dates.

## Main Visa form

- Agency is removed from the Main Visa header, list and header search. Agency remains on incoming-worker and MOFA import lines. Existing header agency values remain in the database for history and no longer provide defaults.
- Nationality, profession, issuing mission/origin, gender, religion and quantity are managed in Visa Allocations. The header shows total allocated workers and both issue dates.
- Enter a Hijri date as `YYYY/MM/DD`, including Arabic digits, or select a Gregorian date. The other date updates automatically and both display after saving. Hijri input is a validated text field; Gregorian input uses Odoo's date picker.
- Conversion uses the bundled Umm al-Qura library, covering 1343–1500 AH. Invalid dates and conflicting pairs are rejected. No additional server package is required for the converter.

## Upgrade steps

1. Back up the database and filestore.
2. Replace the existing `manpower_recruitment` addon with this version, restart Odoo and upgrade the installed module. Do not uninstall it.
3. Open each existing Main Visa. The upgrade creates one initial allocation from its old nationality/profession/origin/quantity where those values are available. Compatible worker links are retained; worker identity, arrival status and employee links are not rewritten.
4. Review the full authorization and complete the allocations. Existing values may represent only one nationality or mission. If old quantities cannot accommodate existing workers, their allocation links remain unset for review. The system does not invent extra capacity.
5. Click **Confirm Allocations**. Editing an allocation requires confirmation again before the next MOFA import.
6. Refresh the browser for updated views. Arabic labels and runtime messages are included.

## MOFA import

The recognized eight-column Issued Visas table supplies each worker's nationality, profession and origin. Numeric passports and leading zeros are retained. The older extraction strategies remain as fallbacks; when they do not expose individual nationality, HR must select it and review the allocation. The importer never defaults every worker to the Main Visa's old nationality.

After **Parse PDF**, inspect Worker Nationality, Profession from PDF, Origin from PDF, Visa Allocation and Allocation Reviewed. Exact nationality/profession/origin matches are selected automatically. Different spellings or languages require an explicit allocation choice and review. **Match Allocations** recomputes suggestions and replaces manual choices, so use it before final review.

Confirm the Main Visa allocations and review every import line before **Import Workers**. Existing worker nationality discrepancies are blocked for correction. Per-allocation capacity is enforced. If individual processing errors occur, the batch remains Ready to Import for correction and retry; successful worker records are reused.

Do not use a mission-filtered profession table as the complete visa allocation. Issued-worker counts are not automatically treated as authorized allocation quantities.

## Verification

- Upgraded a separate Odoo 19 QA database from the installed 3.0.1 addon to the workspace 3.1.0 addon.
- 22 Odoo integration tests passed: allocation totals/limits, missing allocation, nationality checks, review invalidation, migration, both date directions, invalid and inconsistent dates, form onchange behavior, Arabic form labels, and the existing Muqeem scenarios.
- The supplied 18-page PDF completed a real Odoo parse/match/import test with 300 rows and no import errors. All source nationalities and professions were preserved. It included 242 numeric passports, of which 197 had leading zeros.
- The real PDF test used synthetic test capacities and rolled back its transaction. It did not set production allocations or update the business database.
- PDF date `1435/05/11` converted to Gregorian `2014-03-12`.
- Views loaded successfully in Odoo. Arabic form labels and date interaction were tested through Odoo's form framework; browser pixel-level layout and simultaneous-request load tests were not performed.

The prior Muqeem import, employee reuse, audit and RTL fixes remain included. Phase 4 onboarding is outside this release.

Calendar reference: [HijriDate documentation](https://hijridate.readthedocs.io/en/stable/). The bundled library's MIT license is included under `vendor/HIJRIDATE_LICENSE.txt`.
