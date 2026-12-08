# Automatic academic follow-up SMS — 16 November 2026

The saved frozen-model signal now triggers one academic follow-up SMS after the
review case and outbox transaction commits. Traccar Local Service uses **SIM 1**.
The current route is **Test number only**, ending **0709**. Live guardian delivery
has not been enabled.

## What causes a message

- A supported, verified input produces a saved **For academic review** result.
- The result's evidence and model output pass integrity and semantic validation.
- Its follow-up case is **Open** or **In progress**.
- Its notification is still unsent and the phone is configured and reachable.

No academic SMS is sent for **Not flagged**, a resolved case, missing/invalid
evidence, or an already accepted/uncertain notification. A result is an academic
review signal, not a failing grade or an automatic disciplinary decision.

## Current settings

| Setting | Value |
| --- | --- |
| `SMS_MODE` | `test` |
| `SMS_EARLY_WARNING_AUTO_SEND` | `True` |
| `SMS_ATTENDANCE_AUTO_SEND` | `True` — existing attendance behavior retained |
| `SMS_AUTO_SEND` | `False` — general switch remains Off |
| `TRACCAR_SIM_NUMBER` | `1` |

Keep the phone and Django computer on the same Wi-Fi, with **Traccar → Gateway →
Local Service → Enable service** checked. If the phone stops accepting connections,
turn that switch off, wait five seconds, and turn it on again. Use the Wi-Fi
endpoint, currently `http://192.168.1.9:8082`, rather than the cellular endpoint.
Do not send tokens in screenshots or chat.

## Test through EduGuard

If a running Django process has not reloaded its settings, restart it first:

```powershell
# Press Ctrl+C in the existing Django terminal, then:
.\.venv\Scripts\python.exe -B manage.py runserver
```

1. Sign in to the **Principal** account.
2. Open **SMS Notifications**. Check **Automatic attendance SMS: On**,
   **Automatic academic SMS: On**, and **Test number only**.
3. Select **Check phone connection**. This checks authentication without sending.
4. Open **Early Warning**.
5. Under **Subject / class record**, select the existing **DEMO-AI-MATH** /
   **DEMO - AI Presentation** record, then click **Load results**.
6. Tick **I reviewed the submission dates, statuses and exemptions.**
7. Click **Analyze verified inputs** once. Eligible unsent flagged results queue
   and send after the save. Previously saved model results are reused; this does
   not retrain or change their scores.
8. Return to **SMS Notifications → Message history**. Find **Academic follow-up**,
   **Accepted by phone**, and **Attempts: 1**. Check the receiving phone too.
9. Repeat the same analysis once. An already accepted alert must stay at one
   attempt and must not send another copy.

Sample selections: **Amihan** is not flagged, **Bayani** and **Clara** are flagged.
Only a flagged result with an open/in-progress case and an unsent notification
will produce a new message. A prior accepted message or a case already resolved
during earlier testing will not send again. Do not delete history, reopen a
resolved case, or change assessment records simply to force another SMS. Existing
eligible unsent messages can also be sent deliberately through **Send SMS**.

The text identifies the actual student, subject and saved result reference:

> EduGuard TEST: Si [student] ay may academic follow-up sa [subject].
> Makipag-ugnayan sa school adviser para sa pagsusuri at suporta. Ref EW-[id].

The temporary physical test used **SMS Test Learner**, Mathematics - DEMO AI,
and **Ref EW-2** in a separate in-memory database. Its user-confirmed received
SMS is not a production outbox record. The normal interface displays the saved
school/test records already in the centralized database.

## Continuous processing

New ready submissions can trigger post-commit analysis. For input windows that
finish without another Teacher save, the existing processor can run continuously:

```powershell
.\.venv\Scripts\python.exe -B manage.py run_early_warning_worker --user principal --watch
```

This evaluates eligible ordinary class records and sends eligible pending SMS
for the enabled event types. It does not automatically create test scenarios.
Restart an existing processor after configuration changes. Immediate academic
sends after an authorized analysis do not require a separate worker. Timeouts
remain **Delivery needs verification** and are never automatically resent.

## Verification completed

- **599 automated tests**, including **94 focused academic/SMS checks**, passed
  in the isolated test database with no network SMS calls.
- **12 browser checks** passed for Principal/ICT pages at 1366, 900 and 390 px.
- Actual frozen-model inference produced one nonflagged result and one flagged
  result in a disposable in-memory database. Only the flagged result sent an SMS.
  The user confirmed receipt; repeated application sent no duplicate.
- All **50 production tables** and **12 trained artifacts** matched their
  pre-change fingerprints. No migrations, training, threshold changes, school
  grade edits, or live guardian deliveries were performed.
# MySQL precision correction — 17 November 2026

The 38EEAA presentation exposed a database-specific round-trip issue: a worker
score of `0.9682754911201339` was rendered in MySQL JSON as
`0.968275491120134`. The original FloatField retained the worker value. This
caused the pre-write evidence seal and strict duplicated-number comparison to
reject an otherwise genuine saved result, skipping Basil's SMS before any send.

New evidence is now sealed from its persisted database representation. Older
prediction seals can be verified only when reconstructing the two duplicated
score/threshold JSON numbers from their signed FloatFields reproduces the exact
original signed digest, and the numerical difference is at most two binary64
ULPs. Material changes, changes to the authoritative score column and changes to
other output fields remain rejected. Existing records were not re-sealed or
rewritten; model artifacts, thresholds, inputs and grades were not changed.

Eight new regression tests reproduce the MySQL JSON conversion and confirm
tamper rejection, persisted-value sealing and single-send behavior. The full
suite passed **657 tests**; no migration was required. All nine existing model
results passed integrity verification after the fix.

Controlled recovery was limited to the current 38EEAA alerts:

- SMS #21 / Ref EW-8: skipped with zero attempts, then sent once after genuine
  evidence verification succeeded.
- SMS #22 / Ref EW-9: first attempt unconfirmed; retried once only after the user
  explicitly checked that no message existed in Traccar sent history or on the
  receiving phone. Its retained attempt count is 2.
- Both returned `PhoneAccepted`, and the user explicitly confirmed receipt of
  both messages. Older alerts were not automatically resent.

Repeating unchanged analysis does not resend accepted messages. For a fresh
first-analysis presentation, use **Early Warning → Research presentation setup →
Prepare research presentation**, then use the newly generated class throughout.
Historical results and outbox records are retained. Do not disable deduplication
or automatically retry an unconfirmed request.

