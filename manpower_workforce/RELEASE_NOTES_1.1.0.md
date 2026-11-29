# Manpower Workforce — Release 1 build 19.0.1.1.0

## Added

A separate Manpower Workforce tab on the standard employee form, visible to HR officers/managers when Employee Type is Worker. Opening a worker from Workforce Pool uses this same employee form.

- Housing Location: select an existing location belonging to the employee's company. Create locations from the Housing Locations menu.
- Work Willingness: Willing to Work, Refusing to Work, or Under Review.
- HR Readiness Clearance: the existing clearance field for workers without a Recruitment status.
- Marketing Availability and Readiness Issues: computed, read-only fields.
- Arabic tab/section titles and guidance, preserving all 85 previous translation entries.

Recruitment Arrival is not modified. The core addon still depends only on hr and mail. No additional access permissions are granted; housing supervisors do not gain employee-form editing or HR clearance access through this tab. They continue using the existing headcount workflow subject to existing employee access requirements.

The original readiness logic is unchanged: if a Recruitment status exists, it must be ready; the separate HR clearance checkbox cannot override a non-ready Recruitment status. Housing assignment alone does not make a worker ready. Marketing readiness is not full booking availability.

## Upgrade

1. Replace the manpower_workforce folder with the new folder from this ZIP.
2. Restart Odoo and upgrade Manpower Workforce Foundation in Apps. Do not uninstall it.
3. Refresh the browser, open Worker 01, and select the Manpower Workforce tab (القوى العاملة in Arabic).
4. Keep the optional manpower_workforce_oca_naas adapter uninstalled during core testing. Its files are unchanged.

## First acceptance test (HR user)

1. Confirm Worker 01 is active, Employee Type is Worker, and the company is Dalba.
2. In the new tab, select Al Hamara under Housing Location and save. Confirm the location belongs to Dalba.
3. Reopen Workforce Pool and verify Housing Location. Open Al Hamara and check Residents.
4. Keep willingness Under Review initially. Open the draft daily headcount for Al Hamara and click Generate Headcount. Worker 01 should appear. Use a new draft if the existing draft already has lines; generation intentionally does not overwrite snapshots.
5. Set Presence to Present and select Now Willing to Work, then Confirm Audit.
6. Reopen Worker 01: willingness should now be Willing to Work. Readiness remains blocked until HR approval requirements are satisfied.
7. For this manually created worker with no Recruitment status, enable HR Readiness Clearance and save. An active Worker with Willing to Work and clearance should show Ready for Marketing.
8. For a worker managed by Recruitment, complete its onboarding approval through Recruitment; the checkbox must not bypass that approval.
9. Check the new tab in Arabic. Confirm it is hidden for a non-Worker employee and for users without HR access.

## Validation and limits

Offline checks passed: 9 Python files parsed; 5 XML files validated against Odoo's import schema; existing list schemas, references and load order checked; employee view inheritance matched exactly one notebook in the installed Odoo 19 source. Verified the HR-only tab, Worker condition, same-company housing domain and read-only readiness fields. The Odoo translation reader accepted 91 entries yielding 105 rows; all 85 previous English/Arabic pairs are preserved.

All Python business logic and optional adapter files are unchanged. No services, databases or installed Odoo files were modified. The tab has not been rendered or exercised in a live database by this build; installation, screen layout and workflow testing remain for the local test database.

Existing limitations in RELEASE_NOTES_1.0.1.md still apply, including supervisor record-rule isolation. This build is not production approval.
