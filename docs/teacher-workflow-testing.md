# Teacher workspace at Principal review: sample test guide

Ang Teacher dashboard ay gumagamit ng saved records: active assigned students, current-class requirements, sariling lesson plans across school years, at recorded revision requests. Ang deadline counts ay para sa required, non-cancelled schedules sa current school year. Walang sample grades, attendance percentages, o fictional student warnings sa dashboard na ito.

## 1. Principal: create a submission schedule

Pumunta sa **Lesson Plans → Submission schedules → Create schedule**.

| Field | Sample input |
| --- | --- |
| Title | Week 2 - Application Development Lesson Plan |
| Section | Grade 10 - Aguinaldo (2026-2027) |
| Subject | Application Development |
| Week / date range | Week 2 |
| Deadline | November 23, 2026, 5:00 PM, Philippine time; gumamit ng future date kung lampas na ito sa oras ng test |
| Teacher | Renato Tamayo, kung siya pa rin ang adviser/assigned teacher ng section |

Publish once. Expected: isang Pending assignment para sa napiling Teacher. Gamitin ang existing equivalent schedule kung nakagawa na kayo nito, para hindi magkaroon ng duplicate test obligations.

## 2. Teacher: upload the first version

Mag-login sa account ng assigned Teacher. Sa dashboard, dapat makita ang schedule sa **Submission deadlines**. Piliin ang **Submit** sa schedule na iyon; kusa nang mapupuno ang schedule, subject, section, coverage, at title.

- File: isang valid PDF, DOC, o DOCX lesson plan, maximum 10 MB.
- Example filename: `week-2-application-development.pdf`.
- Expected review status: **Submitted**, version **1**.
- Expected timing kung bago ang deadline: **On Time**; wala na sa Pending ang assignment.
- Ang unscheduled upload ay hindi awtomatikong counted sa isang deadline schedule.

## 3. Principal: review and request revision

Buksan ang lesson-plan **Details → Review / update status**.

1. Status: **For Review**; save.
2. Status: **Needs Revision**.
3. Feedback: **Add clear learning objectives and assessment activities.**
4. Save review.

Expected: makikita ng Teacher ang feedback sa dashboard's Revision requests at sa lesson-plan Details. Sa saved review, ang Principal at timestamp ay recorded.

## 4. Teacher: submit a revised file

Piliin ang **Submit revision** sa dashboard o Details.

- Example revised filename: `week-2-application-development-revised.pdf`.
- Expected: version **2**, status **Submitted**, current revision request count decreases.
- Retained ang original file at version-1 feedback sa history.
- Ang deadline timing ay naka-base pa rin sa first upload at current schedule deadline.

## 5. Principal: approve and export

- Status: **Approved**.
- Feedback sample: **Approved for classroom use.**
- Expected Teacher dashboard: Approved count increases, walang active revision request para sa approved plan.
- **Export CSV** sa Lesson Plans: dapat may version **2** at status **Approved**.
- I-download ang version **1** sa Details: dapat original document pa rin.

## Permission at edge-case checks

| Test | Expected result |
| --- | --- |
| Ibang Teacher opens the plan's Details/Download URL | Walang access, kahit may teaching assignment din sa parehong section |
| Teacher tries the Principal Review URL | HTTP 403; hindi makakapag-approve |
| ICT or Guidance opens Lesson Plans | HTTP 403 |
| Teacher uses an old Submit link after submitting | Opens existing own submission, walang duplicate upload form |
| Cancelled/removed/invalid assignment link | Friendly unavailable screen; hindi nagiging unscheduled upload nang tahimik |
| No active school year/current assignments | Clear empty state; retained ang sariling previous lesson plans |
| Existing requirement in an accessible co-teaching class | Readable; status edits require ownership or Principal permission |
| Learning material shared in an assigned class | Downloadable; editing remains limited to its author or Principal |

Ang Grade Management, actual attendance/SMS, AI warnings, at persistent intervention cases ay hiwalay na development work. Hindi ginagamit ang fictional figures bilang Teacher dashboard results.
