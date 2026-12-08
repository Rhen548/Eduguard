# Project cleanup and academic app rename ? 15 November 2026

## Active names

- Python application package: `apps.academic` (retained).
- Django app label: `academic`.
- URL namespace: `academic`.
- All 26 school-data tables: `academic_*`.
- Existing routes such as `/login/`, `/dashboard/`, `/grades/` and `/attendance/` are unchanged.

The actual database remains `eduguard_emergingtech_db`. No school-data tables were dropped/recreated. The 16 migration-history rows and 27 content-type rows were relabelled while retaining their IDs, timestamps, permission foreign keys, and audit references. The foreign-key/index names were also cleaned, including Django-generated names truncated to a legacy-label suffix.

[Django documents that app labels participate in table names and migration references](https://docs.djangoproject.com/en/5.2/ref/applications/). This was handled as a coordinated, backed-up app/database conversion, rather than just editing apps.py or replaying schema migrations. The migration source dependencies/model references now consistently use the current label. Fresh-install migrations and the existing migrated database both pass verification.

## What was removed

- The empty, unused root `db.sqlite3` file; normal application settings use MySQL.
- `templates/eduguard/gradebook_detail.html` and `grades.html`, superseded by the active unified Grade Management workspace. Other Student/Guidance templates remain in use and were retained.
- Unused `GRADEBOOK`, `LESSON_PLANS`, and `REQUIREMENTS` fictional constants and the unused GRADEBOOK import. Remaining preview data is still needed by explicitly labelled, unfinished preview screens.
- Old submission-tracking preview screenshots superseded by the current Teacher Grade Management screenshots. A recovery copy remains in the protected source archive.
- Generated Python bytecode caches outside virtual environments, after verifying they contained only compiled-cache files.

## What was organized and retained

- The existing 28 regression-test modules moved into `apps/academic/tests/`, with imports corrected. A separate migration/rename safety test module was added.
- Useful screenshots moved from the root output folder into `docs/ui-previews/`; documentation references were updated. The unused root output folder is gone.
- ML filenames `PROTOTYPE_USAGE.md` and `prototype_contract.json` became `MODEL_USAGE.md` and `model_contract.json`; code/documentation/notebook source references were updated. Trained artifacts, results, recorded notebook outputs, datasets and run histories were retained. No training or website-model integration was performed.
- `.vscode/settings.json` hides Python bytecode, virtual environments, Jupyter/IPython/font-cache folders and private maintenance backups in Explorer. Hiding these generated/development folders does not uninstall libraries or remove the environment.
- Migrations, tests, security records, uploaded documents, datasets, notebooks and trained models remain because they serve current workflows, verification, recovery or research provenance.

Ordinary JavaScript `Object.prototype` usage inside third-party libraries and historical research wording are not application names; they are retained. The legacy label is deliberately present in the conversion utility/tests and recovery backups so an old installation can be restored and converted safely.

## Protected recovery material

Backups are under `private_media/.maintenance/`, protected by the private-media access rules and an additional `Require all denied` file; they are excluded from Git and Explorer.

- `before_academic_rename_20261115_153254.sql`: original full MySQL backup before renaming.
- `before_source_relabel.zip`: original application/config/documentation source, plus the superseded preview images.
- `rename_baseline.json`: original table counts/fingerprints and backup checksum.
- Additional before-app-rename backups and verification JSON files record the coordinated conversion and identifier cleanup.
- `trained_model_checksums.json`: pre-cleanup checksums for all 12 trained-model artifacts.

Treat source and SQL backups as a matching recovery point. A SQL backup containing the old app label must be converted before normal migration commands are run against the renamed application. Do not delete migration history or use fake migrations as a shortcut. This maintenance utility performs a label/schema rename, not a reset of the database.

## Existing old-label database conversion

With the development server stopped:

```powershell
.\.venv\Scripts\python.exe -B manage.py rename_academic_app
```

The default command only previews the conversion. `--apply` makes a protected backup before changing names, refuses mixed/conflicting schemas, preserves records and IDs, and compares every row fingerprint. It also handles legacy foreign-key/index suffixes and is idempotent after conversion. The current project database is already converted; repeating the command reports that no changes are needed.

After a valid conversion:

```powershell
.\.venv\Scripts\python.exe -B manage.py check
.\.venv\Scripts\python.exe -B manage.py migrate --plan
.\.venv\Scripts\python.exe -B manage.py makemigrations --check --dry-run
```

The verified current state reports no pending migrations and no model changes.

## Verification

- **446 automated tests passed** with fresh academic-label migrations, including role/login/recovery flows, grade calculations, records, attendance, lesson plans, permissions, and rename preview/recovery/idempotency cases.
- The normal password-configuration regression run also passed all 446 tests. The explicit test configuration below passed the same suite using isolated SQLite and local email capture.
- Actual MySQL atomic table/index/foreign-key rename behavior was checked using disposable verification tables; those verification tables were removed. No schema-wide admin privileges were needed.
- All **42 database-table fingerprints** match the original baseline after reversing only the intended metadata-label substitutions. This includes user/password, session, score, attendance, lesson and permission data.
- No legacy labels remain in active MySQL table/index/constraint names, content-type app labels or migration app labels.
- All **12 trained model hashes** are identical. Both the existing final scorer and the version-2 research scorer still run after the filename cleanup.
- Actual pages were rendered read-only for Principal, ICT, Teacher and Guidance users, preserving the expected 200/403 access rules. The restarted development server returned HTTP 200.

Safe regression command:

```powershell
.\.venv\Scripts\python.exe -B manage.py test apps.academic apps.accounts --settings=config.test_settings
```

`config.test_settings` uses an in-memory SQLite database, local email capture and test-only hashing. Normal startup keeps the existing MySQL database and normal password settings.

## Check in VS Code and the browser

1. In VS Code, press **Ctrl+Shift+P**, choose **Developer: Reload Window**, and reopen Explorer if the old paths remain visible.
2. Look for tests under **apps ? academic ? tests**. Hidden environments/caches are still available to Python and Jupyter.
3. In phpMyAdmin, refresh **eduguard_emergingtech_db ? Structure**. School-data table names now start with **academic_**.
4. Open `http://127.0.0.1:8000/` and press **Ctrl+F5**. Use the same accounts and passwords.
5. In the Principal account, check **Dashboard**, **Students**, **Attendance**, **Grade Management**, **Lesson Plans**, and **Advanced Administration**.
6. In the assigned Teacher account **juan01**, check **Grade Management ? DEMO-MATH ? Mathematics ? Grade Recording / Grade Computation / Grade Reports**. Existing scores and the Initial Grade must match the saved record.

The development server was restarted in a hidden background process after maintenance. Its output is retained under the protected maintenance folder; if it is already running, reuse it rather than starting a second server on port 8000.
