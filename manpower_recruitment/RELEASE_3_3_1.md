# Manpower Recruitment 3.3.1

Adds chatter to the Main Visa PDF Import form, including notes, messages, followers, attachments and activities. Key header values, review flags, status and creation details are tracked from this upgrade onward. Existing records gain chatter; earlier changes are not reconstructed.

Completed import details remain locked, while chatter operations remain available. The permanent project instruction in phase3/AGENTS.md requires chatter on all future custom form views and appropriate model support.

Replace the addon folder, restart Odoo, upgrade Manpower Recruitment and refresh the browser.

Validation: 42 Odoo tests passed in an isolated database, including posting a note and an attachment, subscribing a follower and scheduling an activity on a completed import while checking that business data remains locked. The form architecture includes chatter. No live browser visual test was performed. Python/XML/date-view and ZIP integrity checks passed.
