# Manpower Recruitment 3.3.2

## Missing MOFA source columns

The 104-worker document uses wider agency columns and a wrapped Visa Number heading. The positioned parser previously did not recognize that layout, so an older fallback extracted identity details without nationality, profession or mission. Allocation matching consequently remained blank.

The positioned parser now recognizes both verified layouts and extracts complete metadata. The new document produces 104 unique visa rows: 19 India/Mumbai and 85 Philippines/Manila, with matching allocation links when those Main Visa allocations exist. The original 300-worker document remains supported.

After upgrading, open the affected Ready to Import record and click Parse PDF again. Re-parsing rebuilds preview rows and resets manual agency/allocation selections; review them before Import Workers. Match Allocations alone cannot recover fields missing from the original extraction. Completed import records are not rewritten.

## Top horizontal scrollbar

The MOFA issued-worker table has an additional top scrollbar synchronized with the original bottom scrollbar. It is sticky at the top of its table area, appears only when columns overflow, respects left-to-right/right-to-left layout, and recalculates after table resizing and rendering. Pagination and editable rows continue using Odoo's existing relational table.

## Upgrade and validation

Replace the addon folder, restart Odoo, upgrade Manpower Recruitment and refresh the browser for the new assets.

42 existing Odoo tests passed in an isolated database. The actual 104-worker PDF passed extraction, automatic allocation matching and import with no errors in a rolled-back transaction. Both the 104-row and 300-row documents passed full source-metadata checks. Scroll synchronization, RTL/LTR behavior, resizing and cleanup were tested with a simulated DOM; JavaScript syntax and release integrity checks passed. No live browser visual verification was performed. Production data and the installed addon were unchanged.
