# Manpower Recruitment — Odoo 19

## Phase 2 Prototype — MOFA PDF Import

Version: **19.0.2.0.5**

This build starts from the accepted Phase 1 baseline **19.0.1.0.11** and adds the first Phase 2 workflow: importing the MOFA Visa Details PDF.

### Phase 1 baseline retained

- Main Visas
- Incoming Workers kept separate from Employees until arrival
- Recruitment Agency master based on Odoo Contacts
- Assignment history for Main Visa / Agency reassignment
- Manual arrival confirmation and Employee creation
- Employee smart button back to Incoming Worker
- Chatter and tracked operational fields
- Arabic translations and the accepted Arabic Incoming Worker statusbar behavior from v1.0.11

### New in Phase 2

A new menu is available under:

**Manpower Recruitment > Operations > MOFA PDF Imports**

Workflow:

1. Create a MOFA PDF Import record.
2. Upload the MOFA Visa Details PDF.
3. Click **Parse PDF**.
4. The system detects the Main Visa number and reads the **Issued Visas** table.
5. Review the extracted workers and Recruitment Agency matches.
6. Click **Import Workers**.
7. Incoming Workers are created or updated and remain in **Pending Arrival** unless an existing worker already has a later/exception status.

### Agency matching

- **Exact Match**: existing Recruitment Agency is selected automatically.
- **Similar Match - Review**: the closest existing agency is suggested and HR is warned. HR can keep the suggestion or enable **Create New Agency**.
- **New Agency**: the agency does not exist and is created automatically during import unless HR selects an existing agency.

### Duplicate handling

The import first looks for an Incoming Worker using the normalized Passport Number, then the Individual Visa Number. Existing records are updated rather than duplicated.

Changes to Main Visa or Recruitment Agency use the existing assignment-history logic, so previous assignments are retained.

### Audit trail

- Every MOFA import remains as a permanent import record.
- The import record has chatter.
- Created/updated Incoming Workers receive chatter messages.
- The Main Visa receives the import summary and the original MOFA PDF as an attachment.
- Import results show Created / Updated / Unchanged / Error counts.

### Expected result with the supplied MOFA sample

The supplied three-page MOFA printout contains:

- Main Visa Number: **1306208148**
- 7 rows in the **Issued Visas** section
- Agencies:
  - ARIF INTERNATIONAL
  - AL RAZZAQ GROUP OF COMPANY
  - ALHAMD TOURS & TRAVELS

The parser is designed around the actual Chrome-generated MOFA printout layout supplied for prototype testing.

### Important test prerequisite

Create Main Visa **1306208148** in Odoo first, with its Nationality and Job Title. The MOFA PDF does not contain every field required by the Phase 1 Main Visa model (for example Gender / Religion), so Phase 2 matches an existing Main Visa rather than silently creating an incomplete one.

### Recommended test

1. Make sure Main Visa `1306208148` exists.
2. Create the three agencies above if you want to test Exact Match, or leave one/more absent to test automatic Agency creation.
3. Open **MOFA PDF Imports > New**.
4. Upload the supplied `منصة التأشيرات.pdf`.
5. Click **Parse PDF**.
6. Confirm that 7 worker lines are shown.
7. Review Agency Match values.
8. Click **Import Workers**.
9. Confirm that workers appear under Incoming Workers and Main Visa assigned/remaining counts update.
10. Import the same PDF again in a new import record to verify duplicate prevention / Unchanged results.


## v19.0.2.0.3
- Applied the accepted Phase 1 v1.0.11 RTL statusbar fix to the MOFA PDF Import workflow.
- Arabic stage order now starts on the right and progresses left while retaining Odoo's native RTL chevrons.
- Audited all statusbar widgets in the module; Incoming Worker and MOFA PDF Import are both covered by the same scoped RTL rule.


## v19.0.2.0.5

- Added a page-3 visa-signature parser that does not depend on page-1 candidate extraction or PDF coordinates.
- Issued worker detection now anchors on each 10-digit Individual Visa Number and recovers its date, passport, worker name, and agency from adjacent cells.
- Parser diagnostics now include the signature-parser count.
