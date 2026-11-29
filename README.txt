LATEST MANPOWER CUSTOM MODULES
29 November 2026

manpower_recruitment | 19.0.4.1.1
manpower_workforce | 19.0.1.3.0
manpower_workforce_oca_naas | 19.0.1.0.0
manpower_housing_reception | 19.0.1.0.0
manpower_onboarding_operations | 19.0.1.0.1
manpower_pricing | 19.0.0.2.0

This consolidated package includes the latest released manpower addons only.
Existing installation and testing guides are under guides/.
Housing Reception and Onboarding manifest authors were filled in as
Fakhraddin A. Sa'ad. No functional code or module versions were changed.
Existing licensing notices are preserved.

Back up your database and existing addon folders. Replace the six matching
addon folders in your custom addons directory, restart Odoo, update the Apps
list and upgrade the installed modules. Do not uninstall existing modules.
Upgrade Recruitment and Workforce before Reception, Onboarding and the bridge.
Pricing is independent and can be upgraded separately.

The OU bridge is optional: install it only with employees_ext and operating_unit.
It requires these external addons, which are not included in this package.
Recruitment requires l10n_sa_hr_payroll; Onboarding requires base_iban;
Pricing requires account. Standard Odoo dependencies are not bundled.

For Pricing 0.2.0, create a new rate version, load the approved country schedule,
freeze it for testing and select it on worksheets. Earlier frozen rates and
calculation history are preserved. Pricing remains an internal testing app.

This is a consolidation of existing releases, not a new integration-tested
release of all six modules together. Prior validation files are supplied in
guides/. Your running Odoo database was not modified when creating this ZIP.
