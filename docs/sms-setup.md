# Traccar SMS setup and testing

EduGuard uses **Traccar SMS Gateway** from Google Play and the Android phone's
own SIM/text allowance. The selected connection is the phone's **Local Service**,
on the same trusted Wi-Fi as the Django computer.

## 1. Phone setup

1. Install [Traccar SMS Gateway by Anton Tananaev](https://play.google.com/store/apps/details?id=org.traccar.gateway).
2. When asked for the default SMS app, select **Traccar SMS Gateway**.
3. Open **Settings → Gateway Configuration / Gateway**.
4. Under **Local Service**, enable **Enable service**.
5. Use the Wi-Fi **Endpoint**, such as `http://192.168.1.9:8082`.
6. Use the **Token under Local Service**; the Cloud Service token is different.
   Keep both tokens out of screenshots, chat, source files and Git.

The current phone is reachable at `http://192.168.1.9:8082`, and the user confirmed
that **SIM 1** has unli text. These are connection settings, not permanent values:
rerun setup if the phone's Wi-Fi address changes. The other endpoint displayed
by the phone is not the Wi-Fi address used by this integration.

[Official app](https://www.traccar.org/sms-gateway/),
[HTTP API documentation](https://www.traccar.org/http-sms-api/).

## 2. Save the Local Service token privately

In **VS Code → Terminal → New Terminal**, from the EduGuard project folder:

```powershell
.\.venv\Scripts\python.exe -B manage.py configure_sms_gateway --backend traccar_local --url http://192.168.1.9:8082 --sim 1
```

At **Traccar Local Service token (hidden)**, type or paste the token from the
phone's **Local Service** section, then press **Enter**. No characters appear
while typing. Do not put the token in a command argument or send it in chat.

Expected: **Phone settings saved privately**.

Setup backs up the existing private `.env`, updates only the Traccar connection
settings, selects test mode, and sets **automatic delivery Off**. It preserves the
previously authorized recipient ending in **0709** and unrelated settings.
Setup does not contact the phone, send SMS, run migrations or change school records.

The saved fields are `SMS_GATEWAY_BACKEND=traccar_local`, `TRACCAR_LOCAL_URL`,
`TRACCAR_LOCAL_TOKEN`, `TRACCAR_SIM_NUMBER`, `SMS_MODE=test`, `SMS_AUTO_SEND=False`,
`SMS_ATTENDANCE_AUTO_SEND=False` and `SMS_EARLY_WARNING_AUTO_SEND=False`.
SIM numbers are entered as **1** or **2**; the adapter converts these to Android
slot indexes **0** or **1** before sending.

## 3. Check authentication without sending SMS

```powershell
.\.venv\Scripts\python.exe -B manage.py check_sms_gateway
```

Expected: **Phone authentication verified** and **No SMS was sent**.

The check reads the API help page, then makes an authenticated empty request.
Because neither recipient nor message is supplied, Traccar's send handler is
not called. The expected missing-field response verifies the token. Opening the
help page alone only verifies reachability.

Restart Django so the existing web process reads the new `.env`:

```powershell
# In the Django terminal, press Ctrl+C, then:
.\.venv\Scripts\python.exe -B manage.py runserver
```

Restart any running background worker too. In EduGuard, Principal and ICT
Coordinator can also select **SMS Notifications → Check phone connection**.

## 4. Send one personal connection test

1. Sign in as **Principal** or **ICT Coordinator**.
2. Open **SMS Notifications**.
3. Verify **Test number only** and recipient ending in **0709**. Initial setup
   leaves both automatic switches Off; the verified current installation has both On.
4. Select **Send connection test** and confirm once.
5. Find the new **Connection test** entry in **Message history**.
6. Confirm the actual message arrived on the authorized receiving phone.

Expected application response: **Accepted by phone**, if Traccar returned success.
Do not click repeatedly while waiting for the message. The connection test sends
only the new test entry; it does not drain other pending messages.

### What the status means

| Result | Meaning |
| --- | --- |
| Ready to send | Saved and eligible for a send attempt. |
| Accepted by phone | Traccar handed the request to Android's SMS API. Receipt still requires checking the receiving phone. |
| Failed | The request was explicitly rejected, such as an incorrect local token. |
| Delivery needs verification | A timeout, server error or uncertain reply occurred. Check the phone before attempting another message. |

Traccar Local Service does **not** return a message ID or expose a delivery-status
endpoint. Its Android sender registers no sent/delivered callbacks. EduGuard
therefore stores no invented provider ID, does not label an accepted request as
sent or delivered, and does not show a nonfunctional status-check button for it.
See the [official local server](https://github.com/traccar/traccar-sms-gateway/blob/216a8ae363ca00ba03be2ecd1ed33a28c30f4c4d/app/src/traccar/kotlin/org/traccar/gateway/GatewayServer.kt)
and [Android sender](https://github.com/traccar/traccar-sms-gateway/blob/216a8ae363ca00ba03be2ecd1ed33a28c30f4c4d/app/src/traccar/kotlin/org/traccar/gateway/GatewayServiceUtil.kt).

## 5. Attendance and academic follow-up

After verifying the personal connection test, use an existing Teacher attendance
scan or send one already queued academic follow-up through **Send SMS**. The
existing saved-event outbox, test routing, guardian consent and deduplication
remain in place. Reprocessing the same event does not duplicate the saved entry
or resend an accepted/uncertain message.

Automatic delivery remains Off during initial phone setup. The verified current
installation uses `SMS_ATTENDANCE_AUTO_SEND=True` and
`SMS_EARLY_WARNING_AUTO_SEND=True`, with `SMS_AUTO_SEND=False`. Both physical
attendance SMS tests and the actual-model academic SMS test passed and were
confirmed received. See [Teacher attendance testing](attendance-sms-testing.md)
and [academic testing and sample selections](early-warning-sms-testing.md).
Academic sends revalidate sealed model evidence and require an open or in-progress
follow-up case. Resolved cases, unflagged results and invalid evidence do not send.
The global `SMS_AUTO_SEND=True` switch would enable all eligible message types
and is not the current setting. Keep `SMS_MODE=test` for a personal presentation test unless live
guardian delivery is separately authorized. Live delivery requires a valid
guardian number and consent; demonstration scenarios cannot send to guardians.

```powershell
# Optional processor: evaluates eligible inputs and sends eligible pending SMS.
.\.venv\Scripts\python.exe -B manage.py run_early_warning_worker --user principal --watch
```

The phone's Local Service must remain enabled and reachable. An uncertain send
is never automatically retried; verify the phone's sent messages and the
receiving phone before deliberately creating another test.

## Automated verification

```powershell
.\.venv\Scripts\python.exe -B manage.py test apps.academic apps.accounts --settings=config.test_settings
```

The current implementation passed **599 isolated automated tests**, **94 focused
academic/SMS checks**, and **12 browser layout checks**. Phone authentication
passed. The connection test, both QR attendance messages, and one actual-model
academic message were received and confirmed on the authorized number ending
**0709**, through SIM 1. Reprocessing the same academic alert did not send again.
The academic physical test used only a disposable in-memory database; all 50
production tables and all 12 trained artifact checksums were verified unchanged.
Both event automation switches are On; the global switch remains Off.

The earlier SMSGate adapter remains an optional backend (`smsgate_local`) with
its separate credentials and tracking behavior. The selected phone and current
instructions use **Traccar Local Service**.
