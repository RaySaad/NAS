# Phase 4, first version — Onboarding and readiness

Version 19.0.4.0.0 includes all accepted Phase 3 functionality.

## Install

Replace the existing `manpower_recruitment` addon folder, restart Odoo and upgrade Manpower Recruitment. Do not uninstall it. Refresh the browser after upgrading. HR users need HR Officer access and access to the Manpower Recruitment app.

No existing employee salary or contract values are changed by this upgrade.

## Start here

Open **Manpower Recruitment → Operations → Employee Onboarding**. This lists recruitment employees with their readiness status and completed activity count, out of seven.

New recruitment employees receive these seven activities automatically:

1. Medical Checkup
2. Medical Insurance
3. Issuing Iqama
4. Printing Iqama
5. Mobile SIM Card
6. Bank Account
7. Training

For an existing employee, use **Initialize Activities** on the employee's Onboarding tab. A bulk completion or readiness update also initializes missing activities automatically. Initialization never duplicates activities.

Open **Operations → Onboarding Activities** to assign responsible people, view completion details, add notes or attach individual documents in chatter. HR performs completion updates in this first version; assigning a responsible person does not grant that person additional access.

## Complete medical checkups for ten employees

1. On Employee Onboarding, select the ten employees using the list checkboxes.
2. Click **Update Onboarding Activities**.
3. Choose **Medical Checkup**, enter the completion date and optional notes.
4. Optionally upload one shared supporting document.
5. Review the selected employee list, then click **Apply Update** and confirm.

Employees must belong to one company per update. Already-completed activities are skipped, preserving their original date, notes and completion user. Reapplying an update is safe and does not repeat completion. Future completion dates are rejected.

The supporting document remains on the permanent update record. Each completed activity links to that record through **Completion Update**. The activity and employee chatter record the completion. Applied updates retain their original details; additional notes and attachments can still be added in chatter.

## Ready for Marketing

Select one or more employees and click **Approve Ready for Marketing**, or use the button on an employee's Onboarding tab.

- Even when all seven activities are complete, HR must approve readiness.
- HR may approve with unfinished activities by entering a reason in **Notes / Override Reason**.
- The approval records the HR user, timestamp, reason and pending activities. Pending activities remain open and can be completed later.
- Employees already approved are skipped. This first version does not provide a readiness reversal or activity reopening workflow.

Ready for Marketing is an employee recruitment status. The original incoming-worker arrival status is preserved. This version does not automate medical, banking, SIM or government transactions; it records HR's completion and approval decisions.

## Audit and validation

All new forms include chatter. Dates use DD/MM/YYYY and timestamps include the time. English and Arabic terms are included. Company access rules apply to activities and update records.

64 Odoo integration tests passed, including the ten-person bulk update, duplicate prevention, completion preservation, override requirements, pending activities after approval, non-HR restrictions and company validation. Date-format, translation and release-package checks also passed.

Browser verification: the employee list exposes both bulk actions after selection; selected employees populate the update form; applying Medical Checkup updated ten sample employees and displayed the completion summary, dates and chatter correctly.
