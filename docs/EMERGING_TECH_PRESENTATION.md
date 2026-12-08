# Working Emerging Technology flow and presentation test

**Current presentation — 17 November 2026:** use [Attendance and grades research presentation](RESEARCH_PRESENTATION.md). The new, genuinely trained public-data model accepts reviewed absence counts and two numeric grade percentages. Its real inference is integrated with the existing results/case/test-SMS workflow. Its retrospective source evaluation is not validation of future DepEd grades. The verified transition grading policy is documented [separately](DEPED_2026_POLICY.md).

**The remainder of this document records the earlier submission-only OULAD checkpoint.** Its seven submission features and received SMS remain historical evidence of that narrower model, not the new attendance-and-grades experiment. Do not use **Open test records** for the new presentation; select the **ML-** research class in the current guide.

Updated 16 November 2026. The frozen OULAD model is connected to EduGuard. Model results, automatic academic review cases, follow-up history and SMS outbox records use the same database and permanent student identities. Traccar Local Service now automatically sends attendance and eligible academic-follow-up SMS to the authorized personal test number. No model was retrained, no threshold was changed, and existing scores/calendar records were not rewritten.

## Why the existing legacy quarter was blocked

That record has scores but no confirmed period dates. Its current rows also cannot prove which assessments, roster and submissions were known at the trained day-56 cutoff. The period-date form and evidence journal now work, but installing them does not create historical facts for earlier periods. Entering an old submission date today is late encoding, not proof that the system knew it at that past cutoff.

To demonstrate the complete flow now, EduGuard has a separate **DEMO AI 2026** year, **DEMO - AI Presentation** section, and **DEMO-AI-MATH** subject. The demo year is inactive; the real active year and official periods remain unchanged. The assigned Teacher can access this explicitly registered demo through the existing Grade Management forms without granting access to other inactive school years.

The demo contains three synthetic learners and dated WW/PT/exam records. The application captures source evidence at the actual current time and explicitly labels the evaluation **DEMO historical replay**. It does not backdate the server clock or pretend that this is an observed past school prediction. The seven features still use the trained day-56 definition, and the actual frozen model performs inference now.

## Current saved outputs

| DEMO learner | Actual model score | Saved result |
| --- | ---: | --- |
| Amihan | 0.2590 | Not flagged |
| Bayani | 0.9737 | For academic review |
| Clara | 0.8304 | For academic review |

These are **uncalibrated model scores**, not percentages of school failure and not accuracy measurements. The frozen research threshold is approximately 0.4600. Three model results, two review cases and two deduplicated academic-follow-up SMS records are saved. Model metrics remain in `ml_training/final_model/REPORT.md`; no new local accuracy claim is made.

## Principal: exact buttons to test

1. Sign in as **Principal / Super Admin** and click **Early Warning**.
2. Click **Open test records**, then accept the confirmation. The existing demo and saved outputs are reused.
3. The **Subject / class record** field selects **DEMO-AI-MATH — Mathematics - DEMO AI**. Click **Load results** if selecting manually.
4. Verify the compact **Test data** label, **Inputs ready: 3**, and the three entries under **Saved model results**. Expand **Seven saved inputs** for the breakdown.
5. To rerun the unchanged inputs, check the review checkbox and click **Analyze verified inputs**. It must reuse the three frozen results, two cases and two message records; it must not send duplicate alerts.
6. Click **Export model results CSV**, open the file, and compare Student IDs, model scores, cutoff and DEMO context with the screen.
7. Click **View interventions**, then **View case** for Bayani or Clara. Both have a DEMO assignment to the existing Guidance Staff account and a planned follow-up, clearly described as demonstration data.
8. In **Record assistance / update case**, select **In progress**, set **Follow up on** to today or tomorrow, and enter **Action / follow-up note**: `DEMO TEST: Reviewed the missing tasks with the adviser; planned learner follow-up.` Click **Save case update**.
9. Reopen the same case. The status, assigned staff, date and immutable-by-workflow follow-up history must remain saved.
10. To close the DEMO case, select **Resolved**, enter a new action note and **Resolution**, for example `DEMO TEST: Recorded the reviewed support outcome.` Click **Save case update**. A resolution is required. This records a test outcome for a synthetic learner, not real counseling.

You can open `/early-warning/?book=2` directly in the current local database. Do not use a real student's record to imitate the demo's historical dates.

## Teacher and Guidance checks

- Teacher **juan01** owns the DEMO subject/class assignment. Open **Early Warning**, select the DEMO record, and click **Load results**. **Open class record** leads to its saved Grade Management table. The inputs and scores are ordinary database records, not hardcoded UI output.
- Teacher **teacher01** has no matching assignment and must not receive that record's details, analysis endpoint or export. Teachers can view the status of their own academic referrals but cannot record intervention notes or view private follow-up history.
- Guidance **guidance01** can open **Early Warning**, **Interventions**, or its dashboard to see the assigned DEMO cases, then **Open case / View case**. It can save assistance, follow-up and resolution for assigned cases. It does not receive raw gradebook inputs or attendance through these pages.
- Principal assigns actual Guidance Staff and can review all academic cases. ICT handles SMS connection/outbox operations but does not receive academic case or model-input access.

## SMS: Traccar Local Service and the persistent outbox

The previous paid-provider integration was replaced with **Traccar SMS Gateway**
on **16 November 2026**, using the Android phone's Local Service and **SIM 1**.
Existing SMS records, guardian contacts, permission flags and delivery history
are retained. The user confirmed receiving the connection test, both attendance
event messages, and the actual-model academic follow-up test.

The authorized personal test destination ending **0709** remains configured in
the private `.env`. All current test SMS route there; live guardian delivery is
not enabled. `SMS_ATTENDANCE_AUTO_SEND=True` and
`SMS_EARLY_WARNING_AUTO_SEND=True` enable the two event types independently.
`SMS_AUTO_SEND=False` keeps the general switch Off.

### Current interface and behavior

1. Sign in as **Principal** or **ICT Coordinator** and click **SMS Notifications**.
2. Under **SMS connection**, check **Traccar · Local Service**, **Test number only**,
   **Automatic attendance SMS: On** and **Automatic academic SMS: On**.
3. **Check phone connection** verifies authentication without sending. **Send
   connection test** deliberately sends one new test message, without draining
   the pending outbox.
4. A successful request displays **Accepted by phone** and its actual attempt
   count in **Message history**. Traccar returns no provider message ID or
   delivery-status endpoint. Actual receipt is confirmed on the receiving phone.
5. As Principal, **Guardian contacts > Edit guardian contact** continues to save guardian details and SMS permission. ICT retains its technical outbox access.

Attendance queues and sends after valid saved time-in/time-out events, using the
saved server time. Early Warning queues and sends after a valid flagged saved
prediction has an open or in-progress follow-up case. The evidence is revalidated
before dispatch. Unflagged results, resolved cases and invalid evidence do not
send; the same already accepted or uncertain alert is not resent. No network
send is scheduled without a configured gateway.

### Android Traccar connection

The user chose the Google Play **Traccar SMS Gateway** after the other APK was blocked. Traccar is installed, is the default SMS app, and its Local Service is enabled. Private token setup and phone authentication passed. SIM 1 sent one personal connection-test SMS, accepted as outbox #3 in one attempt; the user confirmed receipt on the authorized number ending **0709**. Follow [SMS setup and testing](sms-setup.md); no paid gateway account is needed for this direct connection.

`SMS_GATEWAY` remains the explicit provider/test override. Select Traccar with `SMS_GATEWAY_BACKEND=traccar_local` and private `TRACCAR_LOCAL_URL`, `TRACCAR_LOCAL_TOKEN`, and `TRACCAR_SIM_NUMBER`. Run `configure_sms_gateway --backend traccar_local` to validate these settings, save a protected backup, preserve the authorized recipient and unrelated configuration, and keep `SMS_MODE=test` and `SMS_AUTO_SEND=False`. Setup makes no network requests or database changes. The optional SMSGate adapter remains available separately through its existing backend selection.

The delivery boundary remains provider-independent. A gateway implements:

- `configuration_errors()`: actionable configuration issues; an empty list means the gateway itself is configured.
- `send(recipient, body)`: send once and return a normalized `GatewayReceipt`.
- `status(message_id, recipient)`: check an existing message without resending it.

`GatewayReceipt` carries the verified recipient, one of ACCEPTED / SENT / FAILED / UNKNOWN, provider status text, and tracking capability. Traccar's HTTP 200 response means phone acceptance only: its receipt is ACCEPTED / PhoneAccepted with no provider ID and no tracking capability. It cannot claim SENT or DELIVERED. Other adapters with real IDs retain their existing tracked contract. A confirmed rejection raises `GatewayRejected`; timeouts and uncertain responses require verification and are never automatically retried. Tests mock phone transport and never send real SMS.

The background processor checks eligible academic records and pending SMS for
the enabled event types, including the two independent event switches when the
general switch is Off. Starting it can dispatch eligible existing pending
messages. Traccar messages have no remote IDs or status endpoint and are never
polled or automatically resent. Only tracked adapters with real/queryable IDs
can use status reconciliation and delivery-report polling.

The non-sending `check_sms_gateway` command and **Check phone connection** action
verify the Traccar API page, then authenticate using an empty request with
neither recipient nor message. The expected missing-field response occurs after
authentication without invoking Android SMS sending. **Send connection test**
sends only one new personal test. Both event automations are now On. See
[academic test steps and exact selections](early-warning-sms-testing.md) and
[attendance test steps](attendance-sms-testing.md).

## Automatic processing and preserved history

Saving Grade Management submissions captures source evidence and triggers a post-commit readiness check. Before the cutoff or with insufficient evidence, no model call occurs. The background processor covers observation windows that complete without another Teacher save. Qualified live inputs are frozen, evaluated once, saved, and automatically create review cases/SMS outbox entries when flagged.

Frozen results are historical records. Editing a current score does not rewrite an already frozen cutoff prediction. Raw grades and QR attendance are not inputs to this submission-only OULAD model. The live path retains the missing-history, unknown-submission and outside-reference guards. A DEMO replay cannot be applied to an ordinary class record.

Migration `0018_model_integration_interventions_sms` has been applied. It adds the evaluation context and separate scenario, intervention, follow-up, contact and SMS tables. Existing Student/Enrollment/Gradebook IDs are reused. All 45 pre-existing table contents matched the protected pre-change fingerprints after excluding only the new DEMO additions and normal migration/permission metadata. All 12 trained artifact checksums remained unchanged.

## Verification and restart commands

```powershell
.\.venv\Scripts\python.exe -B manage.py check
.\.venv\Scripts\python.exe -B manage.py test apps.academic apps.accounts --settings=config.test_settings
.\.venv\Scripts\python.exe -B manage.py run_early_warning_worker --user principal
```

At the original model-integration checkpoint, **500 tests** and **15 browser
checks** passed. The current implementation passes **599 automated tests** and
the latest **12 Principal/ICT SMS browser checks**, with no JavaScript/resource
errors or horizontal page overflow. Tests cover roles/CSRF, model contracts,
replay separation, immutable evidence, case conflicts/resolution, failed and
uncertain sends, test routing, post-commit dispatch, deduplication, persistence
and exports. Django checks pass; this SMS change requires no migrations.

**Current presentation readiness:** the model, saved outputs, automatic referrals,
case updates, reports, persistent SMS outbox and Traccar adapter work. The user
confirmed receipt of the connection test, arrival/exit SMS and an academic SMS
triggered by actual frozen-model inference. The academic physical test used a
disposable memory database; it sent once for a flagged result and never for a
nonflagged result or repeated alert. Both automatic event switches are enabled
for the personal test number only. An accepted request is not an API-confirmed
delivery report. All 50 production tables and all 12 trained artifacts matched
the pre-change fingerprints after the academic SMS work.

### Earlier verification checkpoints

The provider removal passed **525 automated tests** in the isolated test database and **6 browser checks** of Principal/ICT SMS screens at desktop, tablet and mobile widths. Existing SMS rows, guardian contacts, academic records and all 12 model artifacts were retained. No migrations or actual SMS sends were performed. Sign-ins during the review updated normal authentication/session records; these were retained as well.

The subsequent Android Local Server implementation passed **557 automated tests** and **12 Principal/ICT browser layout checks** at desktop, tablet and mobile sizes. It includes single-recipient/SIM validation, private configuration, authentication, redirect/proxy protection, immutable uncertain-send IDs, GET-only reconciliation, consent/routing/deduplication and an automatic-Off worker guard. No actual phone SMS was sent by these tests.

The Google Play Traccar replacement subsequently passed **573 automated tests** and **12 Principal/ICT browser checks**. Its SIM 1 payload explicitly uses Android slot 0; local authentication uses the Local Service token without cloud routing. Tests verify empty non-send authentication requests, honest untracked acceptance, no invented IDs/delivery results, no automatic retry, single-recipient test routing and preservation of other outbox entries. All 50 database table contents and all 12 model artifacts were unchanged before the physical test.

The initial physical Traccar SMS test passed on 16 November 2026: one send attempt
to the authorized recipient ending **0709**, phone acceptance, and explicit user
confirmation of receipt. All pre-existing school/model records and both previous
outbox rows were retained. Only the new connection-test outbox row was added.
Attendance and academic automation were subsequently verified and enabled
through their separate switches.

## Automatic attendance SMS — 16 November 2026

`SMS_ATTENDANCE_AUTO_SEND=True` enables attendance post-commit sending. Arrival/exit
messages use the saved student name and actual server-recorded Philippine time.
Personal test routing remains restricted to the authorized number ending
**0709**. The separate academic switch is now also enabled; the general switch
remains Off.

Verification passed **584 automated tests**, **104 focused attendance/SMS checks**, and **12 browser layout checks**. Two QR-view events in an isolated memory database sent two actual messages through SIM 1; the user confirmed receiving both. Production school attendance was not modified for those tests. See [the Teacher test steps and actual sample selections](attendance-sms-testing.md).

## Automatic academic SMS — 16 November 2026

The latest change passed **599 automated tests**, **94 focused academic/SMS
checks**, and **12 browser checks**. A nonflagged actual-model result sent zero
messages; a flagged result created its review case and sent one personal SMS;
reapplying it did not send again. The user explicitly confirmed receipt of
**SMS Test Learner / Ref EW-2**. Both the test fixtures and case/outbox rows lived
only in a disposable memory database. Neither the protected model nor the school
database was changed. [Test the actual interface using these steps](early-warning-sms-testing.md).
