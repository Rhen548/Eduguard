# Automatic attendance SMS — 16 November 2026

Automatic attendance SMS is enabled for the authorized personal test number
ending **0709**, using **Traccar Local Service / SIM 1**. Academic automatic SMS
is also enabled separately; see [its test steps](early-warning-sms-testing.md).
Each valid saved QR time-in/time-out queues its message and sends it
after the attendance transaction commits. Phone acceptance is shown accurately;
it is not a provider delivery report.

## Current settings

| Setting | Value |
| --- | --- |
| `SMS_MODE` | `test` — authorized personal number only |
| `SMS_ATTENDANCE_AUTO_SEND` | `True` |
| `SMS_EARLY_WARNING_AUTO_SEND` | `True` — academic follow-up, enabled separately |
| `SMS_AUTO_SEND` | `False` — general automatic delivery switch remains Off |
| `TRACCAR_SIM_NUMBER` | `1` |

The SMS phone must remain on the same network with Traccar **Local Service →
Enable service** enabled and an active SMS allowance. The Teacher does not need
to press **Send SMS** after scanning.

## Test it yourself in the actual interface

Use the **Teacher** account `teacher01`. An existing eligible example is:

| Field | Selection |
| --- | --- |
| Class section | `Grade 10 - Aguinaldo (2026-2027)` |
| Student | `Juan Dela Cruz` — existing Student ID 3 |
| Date | Today's Philippine date |
| Recording mode | `Time-in`, followed by `Time-out` |

1. Sign in as Teacher and select **Attendance**.
2. Select **Student QR cards**, choose the class section above, then **View students**.
3. Beside **Juan Dela Cruz**, select **View QR card → Download QR image**.
   If testing a different eligible student who has no card, use **Generate QR card** first.
4. Return through **Back to QR cards → Back to attendance**. Select the same
   section and today's date, then **View records**.
5. Under **Recording mode**, choose **Time-in**. Select **Scan QR image** and
   choose the downloaded student QR. **Start camera** is also supported.
6. Check the saved time-in and the SMS on the authorized recipient phone.
7. Choose **Time-out** and scan the same QR again. Check the saved time-out and
   the second SMS.

Expected text starts with:

- Arrival: `EduGuard TEST: Si Juan Dela Cruz ay nakapasok na sa paaralan. Time-in: ... PHT.`
- Exit: `EduGuard TEST: Si Juan Dela Cruz ay nakalabas na ng paaralan. Time-out: ... PHT.`

The date and time come from the saved attendance event and use Philippine time,
including seconds. They are not manually entered or taken from the phone clock.
The TEST marker identifies the personal test routing. Live guardian delivery
retains the normal EduGuard prefix and requires the saved guardian number and consent.

For monitoring, use **Principal or ICT Coordinator → SMS Notifications**.
The connection card displays **Automatic attendance SMS: On** and
**Automatic academic SMS: On**. A successful Traccar request displays
**Accepted by phone**. Actual receipt must be checked on the receiving phone.

## Preserved behavior

- A new scan still updates attendance to that scan's current server time. A
  repeated successful scan is a new event and can produce another SMS.
- Reprocessing the identical saved event does not resend an accepted message.
- Time-out without time-in, invalid QR cards, past dates and unauthorized
  classes do not produce attendance SMS.
- A failed or uncertain SMS does not undo a correctly saved attendance record.
- The attendance switch alone does not dispatch academic/Early Warning messages;
  their independently enabled switch handles eligible academic alerts.
- No Late/Absent rule was introduced. Grade computations, QR identity, class
  permissions, school records and trained model files were preserved.

The optional background worker retries eligible pending attendance entries when
attendance automation is enabled; it does not automatically resend uncertain or
already accepted messages. Immediate successful sends occur after the scan save
and do not require starting the worker. The worker's academic processing behavior
is unchanged.

## Verification completed

- **584 automated tests**, including **104 focused attendance/SMS checks**, passed
  against an isolated SQLite test database with mocked SMS transport.
- **12 Principal/ICT browser checks** passed at desktop, tablet and phone widths.
- Two real QR-view events were saved in a separate in-memory SQLite database and
  sent through the actual Traccar phone: one arrival and one exit for
  **SMS Test Learner**. Both were accepted in one attempt and the user confirmed
  receiving both SMS. No test attendance was inserted into the school database.
- Original school tables and all 12 trained artifacts were fingerprint-checked.
  Normal sign-in/session activity during review was retained.

The initial `configure_sms_gateway` utility intentionally resets automatic
sending during a new phone setup, including both event switches. If the phone
is reconfigured later, verify its connection and restore the intended attendance
and academic settings before expecting automatic messages.
