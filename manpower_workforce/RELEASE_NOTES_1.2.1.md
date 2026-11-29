# Workforce 19.0.1.2.1 — housing assignment refresh

- Register Assigned Housing Locations with Odoo 19's user cache-invalidation hook. Adding, replacing or removing assignments refreshes cached access-rule domains.
- Give the user assignment selector a visible label, grouped layout and Arabic placeholder. Existing housing must be selected; inline creation is disabled.
- Preserve assigned-location and company restrictions. No HR permissions are granted.
- Preserve existing Arabic translations and the optional OCA/Naas adapter.

## Install on your local test instance
Replace the existing manpower_workforce addon folder with this package's folder, restart Odoo, then upgrade Manpower Workforce Foundation in Apps. Do not uninstall. The optional adapter does not need an update for this fix.
Existing data and housing assignments are retained. This package does not change your instance until you install it.

## Retest
As administrator, verify Housing has Al Hamara assigned. As Housing, reopen Housing Locations and create a new headcount. Generate workers, record presence and confirm. Then remove the assignment as administrator and verify Housing loses visibility; restore it and verify visibility returns, without a service restart. Keep an unassigned location invisible throughout.

## Validation
Python syntax, Odoo XML schema, manifest assets, cache-hook inheritance, preserved translations, unchanged adapter and ZIP integrity checked offline. Existing offline authorization checks pass. An Odoo database regression for warmed-cache assignment grants and revocations is included, but not executed here. No local Odoo service or database was modified.
