# Workforce 19.0.1.2.2 — Arabic translation import correction

## Cause and correction
The new "Select housing locations..." Arabic entry in 1.2.1 lacked Odoo's required module comment. Standard PO parsing accepted the file, but Odoo 19 PoFileReader raised AttributeError while reading it during upgrade. Added the missing module metadata without changing any translations.

The housing-assignment cache invalidation and labelled selector fixes from 1.2.1 are retained. Security rules and optional OCA/Naas adapter are unchanged.

## Apply locally
Replace the existing manpower_workforce folder with this ZIP's manpower_workforce folder. Restart Odoo, then upgrade Manpower Workforce Foundation in Apps. Do not uninstall, delete Arabic translations, or change user access rights. The optional adapter does not require an update for this patch.

After upgrade, verify Housing still has Al Hamara assigned, then reopen Housing Locations in the Housing account and create a new daily headcount. Also verify removing and restoring an assignment changes visibility without a server restart.

## Verification
Reproduced the original AttributeError using the actual PoFileReader class from the installed Odoo 19 source, executed in isolation without a database connection. Every packaged PO file now passes that reader, and the new Arabic placeholder is returned with the correct module and view reference. All translation text is preserved. Python syntax, XML import schema, manifest assets and ZIP integrity pass. Verified all packaged files except the translation metadata, manifest version and new release note are byte-for-byte unchanged from 1.2.1.

No Odoo service or database was modified. A full live upgrade was not run; the reported translation-reader failure was reproduced and corrected offline.
