# Manpower Recruitment 3.2.2

All custom date fields in Main Visa, Incoming Workers, contracts, assignment history, MOFA, Muqeem and the recruitment section of Employees now use DD/MM/YYYY, regardless of language or current year. Timestamps retain time as DD/MM/YYYY HH:mm:ss and Odoo user-timezone handling. Hijri fields display and accept DD/MM/YYYY while preserving year-first backend storage and their Hijri labels. Gregorian fields retain the Odoo calendar picker.

Original imported report text, historical chatter messages, database/API serialization and standard Odoo fields outside these custom views are unchanged. This is a view-format change, not a rewrite of dates or calendars.

The permanent requirement is saved in phase3/AGENTS.md. The release validator runs check_date_views.py to catch date fields added to views without the required widget. Future reports and exports must also follow the rule.

Replace the addon folder, restart Odoo, upgrade Manpower Recruitment and refresh the browser to load the new assets. Validation includes XML/Python/JavaScript syntax, date-view coverage, formatting-helper checks and ZIP integrity. Browser interaction has not been verified in this release.
