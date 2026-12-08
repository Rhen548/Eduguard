# Principal at ICT: backend validation checks

Gumamit ng hiwalay na TEST records para sa manual checks. Mag-Ctrl+F5 muna para makuha ang updated schedule script. Walang migration o actual database records na binago sa automated verification; isolated SQLite database ang ginamit sa tests.

## 1. Create Schedule: future date at time lang

Principal account > Lesson Plans > Submission schedules > Create schedule.

| Field | Sample input |
| --- | --- |
| Title | TEST - Week 2 Application Development |
| Section | Grade 10 - Aguinaldo (o existing section na may assigned Teacher) |
| Subject | Application Development |
| Week / date range | Week 2 |
| Teachers | Renato Tamayo, kung assigned pa siya sa napiling section |
| Valid deadline | November 11, 2026, 5:00 PM Philippine time; kung lumipas na ito, gamitin ang bukas, 5:00 PM |

Bago mag-publish, subukan ang mga deadline na ito:

| Input | Expected result |
| --- | --- |
| Kahapon, 5:00 PM | Rejected; walang schedule o assigned roster na mase-save |
| Ngayon, oras na lumipas na | Rejected kahit tama ang date |
| Date lang, walang time | Incomplete; kailangang kumpleto ang date at time |
| Bukas, 5:00 PM | Accepted kung valid din ang section at teachers |

May minimum ang date/time picker. Server time at Philippine timezone ang sinusunod ng helper; may hiwalay na backend check kahit disabled o na-bypass ang JavaScript. Muling chine-check ang deadline bago i-save para hindi makalusot ang deadline na lumipas habang pinoproseso ang form.

ICT account: walang schedule publishing permission. Ang direct GET/POST sa Create Schedule URL ay dapat HTTP 403.

## 2. Edit Schedule: panatilihin ang history

- Sample new deadline: bukas, 5:00 PM.
- Sample reason: `Extended submission deadline for the TEST schedule.`
- Expected: updated deadline, recorded reason/history, retained teacher submissions.
- Sa existing overdue schedule, puwedeng panatilihin ang original deadline habang inaayos ang title. Ang replacement deadline ay dapat future. Hindi binabago o tina-truncate ang original seconds sa isang unchanged deadline.
- Kapag walang binago, walang bagong version/change-history entry.

## 3. Principal at ICT account editing

Gamit ang test Teacher account, subukang gamitin ang username o email ng ibang existing account. Expected: form error; walang duplicate o profile change.

Sample successful profile edit: First name `Demo`, Last name `Teacher`; gamitin ang sariling unique working email ng test account. Expected: saved profile, recorded audit entry.

Password reset: gumamit ng bagong sariling passphrase at kaparehong confirmation. Expected: password lang ang mapapalitan; retained ang latest role, email, profile at active status. Existing authorization restrictions apply: hindi puwedeng mag-reset ang ICT ng Principal o ibang ICT account. Sariling password change ng admin ay dapat manatiling signed in; ibang sessions ng reset account ay kailangang mag-login ulit.

Duplicate-save conflicts show a readable form error. Profile and audit writes roll back together on a failed save. Account creation and profile edits use a consistent locking order before validating shared recovery-email uniqueness.

## 4. School setup: teaching assignment at LRN

| Check | Sample | Expected |
| --- | --- | --- |
| Active assignment + inactive subject | TEST subject marked inactive, assigned Teacher, Active checked | Rejected with subject error |
| Inactive assignment + inactive subject | Same inputs, Active unchecked | Accepted as an inactive assignment |
| Valid LRN | `123456789012`, kung unused | Accepted with the other required student fields |
| Invalid LRN | `１２３４５６７８９０１２` or `123ABC789012` | Rejected; exactly 12 digits, 0-9, ang kailangan |

School-day labels use Philippine local date, kasama ang oras na magkaiba na ang UTC date at Philippine date.

## Verification scope

Regression coverage includes direct invalid POSTs, deadline boundaries, elapsed deadline before publishing, retained deadline seconds/history, ICT authorization, duplicate-save rollback, password/profile isolation, malformed oversized teacher IDs, inactive subjects, LRNs, and Philippine date boundaries. Existing tests also cover login, OTP, lockout, academic document permissions, CSRF and review workflows.

Automated checks do not prove the absence of every possible bug. Real MySQL simultaneous-request behavior is not exercised by the isolated SQLite suite. Grade Management, actual QR attendance, AI integration and persisted interventions remain outside this fix.
