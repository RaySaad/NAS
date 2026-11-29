# Manpower Recruitment 3.1.1

Adds **Establishment Number (700) / رقم المنشأة (700)** to the Main Visa header, above the allocated worker total. The field is editable, searchable, included as an optional column in Main Visas, and changes are recorded in chatter.

Enter the number from the visa document, for example `7001786602` in the supplied screenshot. Existing records start blank. This release adds manual entry; it does not automatically extract this number from PDFs.

Replace the addon, restart Odoo, and upgrade Manpower Recruitment. Existing allocations and issue dates are retained. All 3.1.0 functionality remains included.

The field and view definitions, Arabic translation references, Python syntax, XML and ZIP integrity were checked. This small field addition has not been exercised in a live Odoo browser session.
