# Teacher edit validation: sample tests

These checks cover existing Learning Materials, Requirements and requirement-status editing. No database schema changes are required. Reload open forms after the update to receive their hidden edit-version fields.

## Learning-material details

1. Open one of your own materials in two tabs using Edit.
2. In tab A, change Title to `TEST - Updated Reading Guide` and save.
3. In the older tab B, enter `TEST - Old Reading Guide` and save.

Expected: tab B displays a reload/latest-details error. The saved title from tab A remains. The uploaded file and uploader remain unchanged. Refresh tab B before making a new intended edit.

## Requirement details

1. Open your own requirement's Edit screen in two tabs.
2. In tab A, change the title to `TEST - Updated Reading Reflection` and save.
3. In the old tab B, change it to `TEST - Old Reflection` and save.

Expected: stale edit rejected; tab A's details remain. The section and saved student roster do not move or change.

## Student requirement status

1. Open the same student's Update status screen in two tabs.
2. In tab A: Status `Submitted`; Notes `Checked paper copy today.` Save.
3. In the old tab B: Status `Missing`; Notes `Old browser tab test.` Save.

Expected: stale update rejected. Submitted and the notes from tab A remain, with one recorded status change. The rejected save does not add a history entry. Reload and submit an intended new change to create a later valid history entry.

## Access and file handling

- A Teacher can edit only their own uploaded materials and their own created requirements in accessible current classes.
- If an administrator revokes class access while a form is being processed, access is rechecked before saving. A rejected material upload does not leave a newly stored file; a rejected requirement creation does not leave a requirement or roster.
- Guidance requirement access remains read-only. Principal oversight remains available. ICT does not gain academic document editing rights.

Automated regression tests use isolated records to exercise revocation during validation, stale forms, absent/cross-record version fields, and preservation of existing files/history. Physical simultaneous-request behavior on MySQL is not simulated by the in-memory SQLite suite.
