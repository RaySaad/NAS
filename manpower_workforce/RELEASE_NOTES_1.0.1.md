# Manpower Workforce Release 1 — installation patch

Date: 9 November 2026
Core version: 19.0.1.0.1
Optional OCA/Naas adapter: 19.0.1.0.0 (unchanged)

## Changes

1. Fixed the installation error in `security/groups.xml`: added a `res.groups.privilege` record under Human Resources and linked the existing Housing Supervisor group through `privilege_id`. The group XML ID and name are preserved. The category now belongs to the privilege, as required by Odoo 19. No additional HR permissions or implied groups were granted.
2. Fixed Arabic translation metadata. The original PO file had no module comments or source references; Odoo 19's translation reader expects these and can fail when Arabic translations are loaded. Added references to the existing views, menus, fields, selection values, group, privilege, and Python messages. All 35 original English/Arabic text pairs are preserved exactly. The original unused `Expected` entry is retained but has no active source reference.
3. Updated the core manifest version and README.

## Preserved

- All Python business logic, including Recruitment readiness checks, is byte-identical to the original package.
- The optional `manpower_workforce_oca_naas` addon is byte-identical, including its manifest and dependencies on `employees_ext` and `operating_unit`.
- Core dependencies remain `hr` and `mail`; Recruitment, OCA and Naas modules are not mandatory.
- Existing ACLs, record-rule domains, view definitions and XML IDs are unchanged. `ir.rule.groups` is valid in the inspected Odoo 19 source and has not been renamed.

## Verification performed

Offline checks used the installed Odoo 19 source as read-only reference. No Odoo server was started, database accessed, addon deployed, service restarted, or installed file modified.

- Parsed all 9 Python files and both manifests.
- Validated all 4 XML files against Odoo's import XML schema, and embedded list views against its list schema.
- Checked XML record fields against Odoo 19 model definitions, manifest data paths, record load order, and XML/ACL external references.
- Checked the inherited user-form XPath and optional adapter's Workforce Pool XPath.
- Ran Odoo's standalone PO reader against the corrected Arabic file: 46 translation rows emitted; original Arabic strings preserved.
- Compared the original and corrected files to verify that the optional adapter and Python code are unchanged.
- Checked ZIP integrity and expected addon folder layout.

This is an installation compatibility candidate, not a database-tested or production-approved release. Full view validation, installation with Arabic active, and operational testing still require an Odoo database. The optional adapter requires the customer's compatible `operating_unit_id` employee field, which cannot be verified from this package alone.

## Existing security limitation observed during review

The original company and assigned-housing rules are both group-scoped. Odoo combines applicable group rules with OR, so the company rule can allow supervisors to read records outside their assigned housing within an allowed company. This patch preserves those domains; it does not certify supervisor isolation. Review and test that behavior before production. The existing requirement to supply appropriate employee access for housing supervisors also remains.

## Install on your local test database

1. Extract the ZIP. It contains the two addon folders directly at its root.
2. Replace the existing `manpower_workforce` addon folder in your custom addons path with the corrected folder. Avoid duplicate copies in different addons paths.
3. Restart Odoo and update the Apps list.
4. If the earlier installation failed and the module remains uninstalled, choose Install. If already installed, choose Upgrade.
5. For the first test, install only `manpower_workforce`. Keep `manpower_workforce_oca_naas` uninstalled until its external dependencies and employee OU field are ready.
6. Verify installation, the Housing Supervisor permission under Manpower Operations, Workforce Pool, housing views and daily headcounts. Test Arabic with the language enabled. With Recruitment installed, verify that its onboarding approval still governs readiness.

The user performs these deployment steps; no local Odoo changes were made while preparing this package.

## Reference

Odoo 19 privilege definition: https://github.com/odoo/odoo/blob/19.0/odoo/addons/base/models/res_groups_privilege.py
