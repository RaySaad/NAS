# Manpower Recruitment 3.2.1

Visa Date, Individual Visa Expiry Date, Arrival Date, Contract Start Date and Contract End Date now use Odoo's full numeric date format in Incoming Worker views, including applicable list columns. This includes the year using the selected language's date format instead of the abbreviated current-year display.

Replace the addon folder, restart Odoo, upgrade Manpower Recruitment and refresh the browser. Stored dates and calculations are unchanged. Contract/payroll integration remains as described in 3.2.0.

Validated against the installed Odoo 19 date widget's supported numeric option, with Python/XML and ZIP integrity checks. No live browser verification was performed for this display-only patch.
