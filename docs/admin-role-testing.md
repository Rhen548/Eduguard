# EduGuard: Principal at ICT Coordinator

Ang existing `admin` account ay nananatiling Principal / Super Admin. Hindi binago ang username, password, o Django superuser flag nito.

| Function | Principal / Super Admin | ICT Coordinator / System Admin |
| --- | --- | --- |
| Teacher at Guidance account management | Oo | Oo |
| Pag-assign ng Principal o ICT role | Oo | Hindi |
| Pag-edit/reset ng Principal account | Protected accounts require the existing protected administrator | Hindi |
| Pag-manage ng ibang ICT account | Oo | Hindi; sariling profile/password lang |
| School setup, student encoding, adviser/teaching assignments | Oo | Oo |
| Failed-login monitoring at staff lockout reset | Oo | Oo; hindi Principal lockouts |
| Lesson plans, schedules, reviews, approvals, at academic documents | Oo | Hindi |
| Requirements, grades, attendance, early warning, interventions | Ayon sa available module | Hindi |
| Reports | Academic at school setup | School setup lang |
| Activity log | Lahat | Account, school setup, at login-security actions |

Ang application role ng ICT ay `ICT`. Walang Django `is_superuser` o `is_staff` privilege na ibinibigay sa account creation form. Ang mga business administrator role ay ang Principal (`ADMIN`) at ICT Coordinator (`ICT`); protected pa rin ang existing Django superuser account.

## Sample ICT account

Sa Principal account, pumunta sa **Administrator Accounts → Create administrator**. Sa screen na ito, Principal at ICT Coordinator roles lang ang available. Ang regular Teacher/Guidance account creation ay nasa ICT's User Accounts, o sa Principal's Advanced Administration para sa recovery/support.

| Field | Sample |
| --- | --- |
| Username | `ict_coordinator` |
| First name | `ICT` para sa demo; pangalan ng staff para sa actual account |
| Last name | `Coordinator` para sa demo |
| Email | Sariling working email ng ICT; iba sa Principal email para sa OTP |
| Role | **ICT Coordinator / System Admin** |
| Active | Checked |
| Password at confirmation | Parehong sariling passphrase na may 12 o higit pang characters |

Pag-login ng ICT, ang expected dashboard ay **System Administration**. Nakikita ang School Setup, User Accounts, Login Security, Activity Log, Students, at School Setup Reports.

## Permission tests

1. Bilang ICT, gumawa ng Teacher account at Guidance account. Expected: puwedeng ma-save; wala sa role dropdown ang Principal at ICT.
2. Bilang ICT, buksan ang `/lesson-plans/`, `/lesson-plans/schedules/`, at `/requirements/`. Expected: HTTP 403; walang academic file access.
3. Bilang ICT, tingnan ang Principal sa User Accounts. Expected: restricted; walang Edit/Set password action para rito.
4. Bilang ICT, i-edit ang sariling profile. Expected: locked ang role; hindi puwedeng i-deactivate ang sarili.
5. Bilang Principal, buksan ang Lesson Plans at ang ICT account. Expected: available pa rin ang academic review at ICT management.
6. I-test ang Forgot password gamit ang totoong unique ICT email. Expected: existing OTP flow, at ICT pa rin ang role pagkatapos ng password recovery.

## Login lockout

Panatilihin ang existing policy: **5 failed attempts, 5-minute temporary lockout**. Username at IP address ang scope; hindi global school-IP lockout. Makikita ang countdown, at may targeted staff reset sa Login Security. Hindi binago ang login/OTP handlers o lockout duration para sa role split.

### Self-service unlock gamit ang email OTP

Available na sa lockout page ang **Unlock using email OTP**. Magagamit ito ng Principal at ICT nang magkahiwalay kahit parehong locked; available din sa eligible Teacher/Guidance accounts.

| Field | Sample input |
| --- | --- |
| Username | `admin` para sa existing Principal; aktuwal na ICT username, hal. `ict_coordinator`, para sa ICT |
| Registered email | Ang unique working email na nasa account's My Account profile |
| Unlock verification code | Ang totoong six-digit code mula sa pinakabagong **Account unlock verification code** email |
| Login password pagkatapos ma-unlock | Kasalukuyang password ng account |

Gamitin ang parehong browser at network kung saan na-lock ang login. May 5-minute expiry, 5 verification attempts bawat code, 60-second resend cooldown, maximum 5 code requests bawat account/hour, at 15 requests bawat network IP/hour. Ang cooldown at attempts ay nasa database at hindi mareseset sa refresh.

Expected: successful verification clears only that account/IP's failed attempts; retained ang ibang account/IP lockouts at login history. Walang automatic sign-in at walang password/role change. Nasa Activity Log ang successful self-unlock. Magkaiba ang unlock code at Forgot Password code.

Para sa test ng dalawang Admin: i-verify muna ang kanilang registered emails sa profile; i-trigger ang lockout sa magkahiwalay na browser sessions; i-request at gamitin ang sariling code ng bawat isa. Pag-unlock ng Principal, dapat locked pa rin ang ICT hanggang mag-verify din ito. I-test gamit ang mga account na kontrolado ninyo.

Kung hindi dumating ang email, i-check ang spam folder at resend limits. Puwedeng mag-login pagkatapos ng original lockout expiry, o gumamit ng authorized technical support sa server. Walang public instant-unlock bypass.

Gumamit ng test Teacher account para sa lockout demo. Expected: HTTP 429 kapag umabot sa limit; makakabalik matapos ang expiry o authorized targeted reset.

## Lesson-plan schedule test

Gamit ang Principal account:

- Deadline: **November 23, 2026, 5:00 PM** kung future pa ito sa oras ng test.
- Reason for edit: **Extended submission deadline.**
- Expected: updated deadline, previous details sa change history, at preserved submissions.
- Cancellation: gumamit ng hiwalay na TEST schedule; reason **Duplicate schedule; use the updated Week 1 schedule.**
- Expected: Cancelled status, sarado ang bagong uploads/revisions, retained ang documents/reviews.

Grade Management is available to authorized Principal and Teacher accounts; ICT access remains restricted.

## Principal daily workspace

- Academic links: Lesson Plans, submission schedules, learning materials, requirements, at Principal reports.
- Administrator Accounts: Principal at ICT Coordinator accounts lang ang listahan; hiwalay sa regular staff support.
- Activity Log: oversight ng recorded school/system actions.
- My Account: sariling profile, recovery email, at password. Locked ang role at active status.
- Advanced Administration: school setup/student encoding, all staff accounts/passwords, login lockouts, at setup exports kapag kailangan ang technical support/recovery.

### Sample checks sa Principal

| Action | Sample / expected result |
| --- | --- |
| Open Dashboard | May Review lesson plans at Submission schedules; walang direct School Setup o Login Security link |
| Open Administrator Accounts | Principal at ICT accounts lang; Create administrator has only those two role choices |
| Open My Account | Halimbawa para sa demo: First name `School`, Last name `Principal`; preserved ang sariling role at active status |
| Change my password | Sariling passphrase na 12+ characters; confirmation matches; logged in pa rin pagkatapos mag-save |
| Open Advanced Administration | Available ang school setup, all accounts/password reset, Login Security, at setup reports |
| Open Students | Read-only directory sa Principal main workspace; student encoding is in Advanced Administration |
| Sign in as ICT | Nananatili ang normal School Setup, User Accounts, at Login Security menus |

Ang grouping na ito ay pag-aayos ng araw-araw na workflow. Retained ang authorized Principal recovery access sa backend; hindi inaalis ang Super Admin permissions.

## ICT Coordinator completion — 15 November 2026

Parts 1–5 are ready for manual acceptance testing. The existing Principal design, role boundaries, account recovery, school relationships and saved records are retained. Actual SMS gateway setup and sending are deferred to **16 November 2026**, at the user's request.

### 1. Dashboard

1. Sign in using **ict_coordinator**, or your existing ICT account.
2. Click **Dashboard**, then press **Ctrl + F5**.
3. Check **System Administration**, the active school year, **School administration at a glance**, **School management**, **Access and security**, **More school records**, and **Recent administrator activity**.
4. Click **Reports**, **School Setup**, and **Create user**, returning to **Dashboard** between checks. They open the same existing screens.
5. Under **School management**, each of the seven **Manage ...** links opens its existing setup list. The number beside each heading is the saved record count across school years.
6. Narrow the window. The summary strip and setup rows adapt; tables scroll inside their own panels.

No new navigation buttons, academic privileges, fabricated totals or database tables were introduced.

### 2. User Accounts — sample inputs

Click **User Accounts → Create user**.

| Field | Sample input |
| --- | --- |
| Username | `ict_test_teacher` |
| First name | `Mika` |
| Last name | `Reyes` |
| Email | Your own working email that is not already used by another EduGuard account |
| Role | **Teacher** |
| Active | Checked |
| Password / confirmation | The same private passphrase with at least 12 characters |

Click **Save account**. Expected: the account appears in **User Accounts** and the school-account total increases.

1. Search for `ict_test_teacher` and click **Edit account**. Change the first name to `Mika Anne`, then **Save account**. The saved name should appear.
2. Open **Edit account** again, uncheck **Active**, and click **Save account**. The account remains listed as **Inactive**, and its existing browser session loses access.
3. Edit again, check **Active**, then **Save account**. The same account becomes available again; its linked school records remain.
4. Click **Set password**, enter the same new private passphrase twice, and click **Set new password**. Older sessions for that account must sign in again.
5. Principal and peer ICT accounts must show **Restricted account**, with no editing or password action available to this ICT user. The creation form offers only **Teacher** and **Guidance Staff**.
6. Trying an already-used username or recovery email should return a field error and preserve existing accounts.

The password-save path now returns an actionable form error and rolls back the change if its database/audit write fails. The failure regression is tested in the isolated test database.

### 3. School Setup — connected records

Use the current active school year; no school-year switch is needed for this sample flow.

1. Click **School Setup → Class Sections → Add class section**.
2. Enter section name `ICT Test Section`, choose an existing grade level and the active school year, and select **Mika Anne Reyes** (the test Teacher) as **Adviser**. Click **Save record**.
3. Click **Subjects → Add subject**. Enter code `ICT-TEST-MATH`, name `ICT Test Mathematics`, keep **Active** checked, then **Save record**.
4. Click **Teacher Assignments → Add teacher assignment**. Select the same teacher, subject and section, keep **Active** checked, then **Save record**.
5. Click **Student Records → Add student record**. Sample LRN: `999999997001` (use another unused 12-digit LRN if it already exists); First name: `Alex`; Last name: `Reyes`; Status: **Active**; Section: **ICT Test Section** in the active year. Enter a valid birth date if needed. Click **Save record**.
6. On the student's row, click **View profile**. Confirm the same LRN, current section, adviser and setup history. The ICT profile should not display grades or attendance history.
7. Open **Grading Periods → Edit** for an existing period. Enter an end date earlier than its start date and click **Save record**. Expect validation errors and unchanged saved dates. Click **Cancel** afterward.
8. Existing school-year activation and section changes preserve saved grades, attendance and requirement relationships. These transitions were tested with isolated records. Date checks now inspect both assessment dates and due dates, including inconsistent legacy date pairs, before accepting a period change.

### 4. Activity Log

1. Click **Activity Log** after the preceding saves.
2. Find the account and setup actions. A student edit should read **Updated student record.** with readable field changes. It should not show the internal JSON representation for recognized setup entries.
3. Original audit messages remain unchanged in the database. Malformed legacy entries still render safely.
4. Check **Next** and **Previous** if there is more than one page. The page contains only authorized technical activity; academic review and gradebook audit entries remain restricted.
5. Return to **Dashboard**. Its recent activity uses the same readable formatting.

### 5. Login Security and School Setup Reports

1. Click **Login Security**. Use **Search username or IP** and **Search**; click **Clear** to restore the list.
2. Check the entry labels: **Locked**, **Expired**, **Below lockout limit**, **Expiry not recorded**, or **Incomplete entry**. These are derived from saved expiration records and current failure totals; viewing the page does not clear attempts.
3. To exercise **Reset attempts**, use the test Teacher account you created. After five failed sign-ins in a separate browser, return as ICT and reset that teacher's matching username/IP entry. Confirm the prompt. Only the selected username/IP pair should clear; other attempts and sign-in history remain.
4. A Principal lockout must remain protected from ICT resets. The existing five-attempt, five-minute policy and email OTP recovery are unchanged.
5. Click **School Setup Reports → Print summary**. The print view includes saved technical totals and hides the export-card grid.
6. Click **Export summary CSV**. Then use **Export CSV** under **Student Records**, **Class Sections**, **Subjects**, and **Teacher Assignments**. Compare the saved values with their setup lists.
7. The CSV contains the literal LRN. When using Excel, import the LRN column as **Text** to retain any leading zero; spreadsheet automatic number formatting does not change the file contents.
8. Open a setup list, search for a record and click **Export CSV**. That export should follow the list's search.

### Verification

- **520 automated tests passed** using `config.test_settings` (isolated in-memory SQLite and local email capture).
- **87 focused tests passed** for the ICT completion, account workflows, school setup, student directory and calendar validation.
- **29 earlier focused tests passed** for role separation, existing admin interface and Principal dashboard isolation.
- **46 read-only ICT page/form/report checks** returned HTTP 200; seven protected academic/Principal routes returned HTTP 403 as expected.
- **28 browser checks** passed across seven pages at widths **1600, 1366, 900 and 390 px**, with no page overflow, JavaScript errors, missing assets, unknown icons or nested forms. Report print rendering was also checked.
- Fingerprints matched across **all 50 database tables** and **all 12 trained model artifacts**. No migrations, real account changes or SMS sends were performed.
- Screenshots: `docs/ui-previews/ict-coordinator/`. Protected verification records: `private_media/.maintenance/ict-review/`.

The next task remains **free SMS connection and an actual phone-receipt test**, deferred until tomorrow.

