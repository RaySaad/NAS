# Manpower Workforce Foundation — Odoo 19

**Release:** 19.0.1.2.0 (housing supervisor permissions; pending live acceptance testing)

See RELEASE_NOTES_1.2.0.md for the latest changes, checks, and upgrade instructions.

Core addon requires `hr`, `mail`; no `employees_ext`, OCA, or recruitment dependency.

## Included
- Native `hr.employee.employee_type == 'worker'` Workforce Pool.
- Separate willingness/readiness signals. The module never overrides native Employee Type.
- Housing location and daily headcount snapshot with presence, absences and willingness changes.
- HR-only readiness clearance for legacy workers; if Recruitment status exists, approved onboarding controls readiness instead.
- Role-scoped housing supervisor group, access rules, audit history, Arabic translation starter.

## Important Release 1 limitations
- Marketing readiness is **not** actual booking availability until leave, employment eligibility, assignments, and compliance integrations are attached in subsequent releases.
- Housing supervisor can update worker willingness via confirmed headcount, but the Recruitment onboarding approval safeguard stays intact.
- The housing location currently represents a location (building/room/bed structure and print PDF follow later).
- No financial accounting or payroll posting is included. No OCA OU logic in core.
- The customer-specific `employees_ext` update must be deployed separately to restore native employee type and migrate legacy Employee Sector safely.
- Validate in Odoo 19 Enterprise staging before production.

## Setup
1. Install the addon in staging after developer has restored native `employee_type`.
2. Grant Manpower Housing Supervisor to internal housing users. Keep Employees access set to No for a supervisor-only role; headcounts use scoped worker snapshots and do not require private employee access.
3. As administrator, set Assigned Housing Locations on each supervisor user.
4. HR creates Housing Locations, assigns employee housing, reviews worker classification and sets readiness clearance for legacy workers where applicable.
5. Housing supervisor creates Daily Headcount, clicks Generate Headcount, records every presence, notes exceptions, selects Now Willing where applicable, and confirms.

Do not change any customer accounting data to test this release.
