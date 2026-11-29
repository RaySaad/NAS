# Manpower Recruitment 19.0.4.1.1 — Worker classification

## Fix

Confirm Contract previously created an employee without specifying Employee Type, so Odoo used its default Employee value. Recruitment now explicitly passes employee_type = worker when creating a new employee from an Incoming Worker.

Odoo 19 exposes this native field through the employee's hr.version record. No custom classification field or Workforce dependency is added. Existing Muqeem synchronization and payroll transfer do not overwrite Employee Type.

With Workforce installed, newly created recruited workers should appear in Workforce Pool and show the Manpower Workforce tab to HR users. Recruitment readiness still starts at New: classification does not approve onboarding or make the worker ready for marketing.

## Preserved

- HR and payroll permissions, arrival and salary validations, duplicate-passport protection, employee linkage and repeat-confirmation behavior.
- Payroll transfer, salary/allowance values, contracts, onboarding and MOFA imports.
- All Arabic translations, date widgets and earlier fixes.
- Existing employee classifications, including manual corrections. No migration or mass reclassification runs on upgrade.

Only the employee-creation values in worker_contract.py and the manifest version change, plus these release notes. The Workforce addon needs no update.

## Upgrade and acceptance test

1. Replace manpower_recruitment with this ZIP's folder, restart Odoo, and upgrade Manpower Recruitment in Apps. Do not uninstall.
2. Use a new test Incoming Worker (or one with no employee/confirmed contract yet). Confirm arrival, enter valid contract terms, then Confirm Contract using the normal authorized user.
3. Open the newly created employee. Employee Type should already be Worker without manual editing.
4. Verify the Manpower Workforce tab and Workforce Pool entry, then check salary/allowances and Recruitment Arrival information.
5. Confirm readiness remains controlled by Recruitment onboarding and willingness.

Your employee already corrected manually requires no further change. Previously created employees are not repaired automatically; review any others individually.

## Verification

Offline regression checks executed the actual confirmation method with record doubles. The previous code reproduced Employee; the patched code produced Worker for all new employees in a batch, retained identity/status/linkage, avoided duplicates on repeat confirmation, and did not change existing linked employee types. Permission, arrival, salary and duplicate-passport rejection cases passed.

Source inspection confirmed the native Worker selection and employee/version inheritance in the installed Odoo 19 source, and that payroll/Muqeem handoffs do not write employee_type. Python syntax, manifest paths, XML parsing, fixed-date-widget checks and ZIP integrity passed. All other original files are byte-identical to v4.1.0.

No local Odoo files, services or databases were changed. Live installation and employee/version/payroll workflow verification remain for your local test database; record doubles do not replace a live Odoo test.
