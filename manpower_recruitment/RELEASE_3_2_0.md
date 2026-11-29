# Manpower Recruitment 3.2.0

## Visa expiry and status

- Main Visa expiry defaults to its issue date plus two Gregorian years. HR can override the expiry for exceptions. Changing the issue date recalculates the two-year default; check any exception again after changing the issue date. February 29 maps to February 28 in a non-leap expiry year.
- The Main Visa shows Gregorian expiry and its Hijri equivalent, within the supported Umm al-Qura calendar range.
- Individual Visa Expiry Date is calculated as the worker's MOFA Visa Date plus 90 days. It recalculates if the source issue date changes and remains blank if there is no issue date. Muqeem's reported visa expiry remains a separate source field.
- Main Visa status is Active, Expired, Cancelled or Completed. A visa remains valid on its expiry date and becomes Expired afterward. A daily scheduled action refreshes time-dependent statuses; edits also refresh the status.
- Completed means every allocation has its allocated quantity of workers with individual visa numbers, regardless of arrival. Cancelled, visa-cancelled and replaced workers do not fulfill an allocation. Archiving a worker does not erase the issued visa from the calculation. A Main Visa with no allocation lines is not automatically Completed.
- Cancellation takes precedence over completion; completion takes precedence over expiry. Cancel Main Visa and Restore Main Visa retain worker records. Restoring recalculates the appropriate status. Status does not prevent loading historical MOFA records.
- Main Visa lists show issued visa counts and status. Incoming Workers include individual expiry and a Visa Expired Before Arrival filter.

## Arrival and contract details

1. Confirm arrival manually or through the Muqeem import. Arrival now records the worker's arrival without creating a new employee.
2. HR opens Incoming Worker > Contract Details and enters duration in whole years, positive basic salary, and any applicable allowances. Zero is valid for unused allowances.
3. Amounts are monthly SAR: Basic Salary, Food, Housing, Transportation, Project, Incentive and Others. Total Monthly Package is calculated.
4. Contract Start Date follows Arrival Date. Contract End Date is the day before the anniversary after the specified duration. Correcting arrival also corrects these dates.
5. Click Confirm Contract and Create Employee. The action requires an arrived worker, arrival date, positive duration and positive basic salary. Only an HR Officer can confirm. Repeated confirmation does not duplicate an employee.

Confirmation records the approver and time. Confirmed financial terms are read-only. Existing employee links remain intact; HR can use Confirm Contract to record terms for an already-linked worker without creating another employee. Existing records are not given invented salary amounts or approvals.

Contract details are recruitment records on the Incoming Worker, accessible from the employee's Incoming Worker smart button. This release does not create payroll contracts, salary rules or payslips. Muqeem import lines retain their employee link as it stood at import time; they may be blank when contract confirmation happens later.

## Upgrade

Replace the existing `manpower_recruitment` folder with this complete addon, restart Odoo, then upgrade Manpower Recruitment in Apps. Refresh the browser. Keep the installed module and its data; do not uninstall it.

Existing allocation, agency, 700 number, MOFA/Muqeem and employee links are preserved. Existing issue dates provide the default expiry calculations. Review exceptional Main Visa expiry dates after upgrading. Ensure Odoo's scheduled actions run so expiry statuses advance daily.

## Validation

- Odoo 19 Enterprise isolated QA database: 32 tests passed, including Gregorian leap-year expiry, editable expiry in the form, 90-day calculation, all four statuses, daily expiry, contract validation, permissions, Arabic labels, existing employee retention, repeated confirmation and Muqeem regression coverage.
- Supplied 18-page MOFA PDF: all 300 rows parsed, matched and imported; all 300 individual expiry dates checked; complete test allocations reached Completed. Synthetic test allocation quantities were used only for QA.
- 10 standalone Muqeem parser tests and 9 translation checks passed.
- Python/XML/catalog and release ZIP integrity checks passed. No production database or installed addon was changed. Browser visual inspection and a historical v3.1.1 database upgrade were not performed; the QA run covered a fresh installation and a subsequent module upgrade.
