# EduGuard ML presentation — 17 November 2026

Ito ang kasalukuyang attendance-and-grades **research presentation**, na pinahintulutan noong 17 November. Gumagamit ito ng totoong trained model at persistent database records. Hindi hardcoded ang prediction results.

Selection update, 17 November: **Early Warning** now automatically selects the
latest authorized research presentation record. The default dropdown contains
only its analyzable **Research Period 2**, using the shorter section/period/subject
label. **Prepare research presentation** redirects directly to the new selected
record. Use **Previous records** for older classes, previous source periods and
legacy submission-model tools; **Current presentation** returns to the latest
record. Old bookmarks remain accessible. No class, grade, prediction, case or SMS
history was deleted. The full regression suite passed **665 tests**, including
selection, automatic redirect, history access, role scoping and read-only checks.

## Ano ang ipinapakita

**Teacher scores + reviewed attendance → verified model inputs → actual ML inference → saved result → review case → personal test SMS → Guidance follow-up → export.**

Ang public training source ay [UCI Student Performance](https://archive.ics.uci.edu/dataset/320/student-performance), Cortez (2008), [DOI 10.24432/C5TG7T](https://doi.org/10.24432/C5TG7T), CC BY 4.0. Portuguese course lang: 649 actual source records, hindi simulated learners. Hindi pinagsama ang overlapping Math/Portuguese students.

| Item | Actual saved run |
| --- | --- |
| Run ID | `20261117_103700_0a9bb11a` |
| Algorithm | Logistic regression, selected through training cross-validation |
| Inputs | Source absence count, G1 × 5, G2 × 5 |
| Target | Source G3 × 5 below 75 |
| Split | 389 training / 130 validation / 130 held-out test records |
| Held-out accuracy | **95.38%** |
| Dummy accuracy | **80.00%** |
| Balanced accuracy | 94.23% |
| Precision / recall | 98.04% / 96.15% |
| False alerts / missed outcomes | 2 / 4 |
| Research threshold | 0.71 |

**Mahalagang sabihin sa prof:** source grades are 0–20, multiplied by 5 for percentage representation. They are not equivalent to DepEd transmuted subject grades. The source does not document when absences accumulated, so the evaluation is retrospective research, not verified prospective prediction. The 95.38% is source-test accuracy, not accuracy measured on your client school. The exact future **DepEd subject grade below 75** target remains unvalidated. An SMS or a software test does not establish predictive validity.

Ang presentation learners sa system ay malinaw na simulated records. Hindi sila ginamit sa training at wala silang actual observed future school outcome. Their saved **Initial Grade percentages** serve as explicit research input proxies, not official report-card-grade features. The research model is restricted to registered research classes; it cannot silently score ordinary school records.

## Bago magsimula

1. Buksan ang Traccar sa Android. **Gateway → Local Service → Enable service** must be checked. SIM **1** ang may text allowance.
2. Ikonekta ang laptop sa parehong Wi-Fi o sa hotspot ng phone. Maaaring magbago ang endpoint kapag nagpalit ng connection.
3. Sa terminal sa project folder, run:

   ```powershell
   .\.venv\Scripts\python.exe -B manage.py check_sms_gateway
   ```

   This authenticates without sending a message. Kapag failed, ayusin ang endpoint/service first. Do not repeatedly send tests to diagnose an unreachable phone.
4. Restart Django after private environment changes:

   ```powershell
   .\.venv\Scripts\python.exe -B manage.py runserver
   ```

5. SMS remains in **test mode**, routed only to the authorized personal number ending **0709**. Walang message sa actual parent/guardian. Traccar reports **Accepted by phone**, which is different from confirmed handset receipt. Network/SIM delay may occur.

The current saved endpoint is `http://10.82.204.64:8082`. After the phone reconnected, authentication passed. A new **actual research-model-triggered SMS** for **SMS Research Test Learner**, Ref **EW-1**, was accepted in one attempt and the user explicitly confirmed receipt. That acceptance test used disposable in-memory school records, so it did not consume the prepared class's first prediction or add a production message-history row. Its evidence is retained in the protected maintenance report. Earlier attendance/submission-model messages remain separate history.

## Verification checkpoint

- Full Django regression suite: **638 tests**, using isolated SQLite and mocked external delivery.
- Real frozen-model acceptance: three computed outputs, two referrals/outbox items, unchanged-input deduplication, CSV persistence and Principal/Teacher/Guidance workflow in an isolated database.
- Browser checks: **21** desktop/tablet/mobile layouts, no JavaScript/resource errors; active navigation and input confirmation checked.
- Executed Jupyter notebook: actual metrics, confusion matrix and real inference; no retraining or school writes during notebook execution.
- Real phone acceptance: one new research alert, receipt explicitly confirmed by the user, zero duplicate sends on repeated analysis.
- Integrity audit: original gradebooks, assessments, scores, results, roster identities and policy contents retained; all **12** prior model artifacts unchanged. Normal separately logged QR departure/login activity was retained rather than reverted. New research data and approved schema/default-policy changes are recorded separately.
- Django system check passed; `makemigrations --check --dry-run` reported no missing migration.

Software checks establish functioning integration, not school predictive validity or a guarantee that no future bug can occur.

## A. Ipakita ang naka-save na inputs — Teacher account

Use the assigned Teacher account **juan01** and its existing password.

1. Click **Grade Management**.
2. Piliin:

   | Field | Selection sa prepared class |
   | --- | --- |
   | School year | **ML Research 20261117** |
   | Grade level | **Grade 7** |
   | Section | **ML Presentation B39C4A** |
   | Subject | **ML-B39C4A — Attendance and Grades Research B39C4A** |
   | Grading period | **Research Period 2** |

3. Click **Load Record**. Direct local link: `/grades/4/`.
4. Sa **Score Entry**, select **Written Work**, **Performance Tasks**, and **Examination** to show saved scores. Each assessment has maximum 100; Amara has 90, Basil 60, Celia 40 in each component. Thus current Initial Grades are 90, 60, 40.
5. Click **Computation** to show the component totals, percentages and weighted results. **Reports** uses the same Student IDs and saved results. No re-entry needed.
6. Change **Grading period → Research Period 1**, then **Load Record**. Previous Initial Grades are Amara 90, Basil 65, Celia 45. Direct link `/grades/3/`.
7. Para sa sariling score test: bumalik sa **Research Period 2**, enter a valid score in the visible assessment, fill **Reason for change** with `Research test: corrected score from checked assessment.`, then click **Save changes**. Open **Computation** and reload: the saved computation must match. Scores must stay between 0 and the assessment maximum.

For a clean initial presentation, keep the original inputs or create another research class before rehearsing changes. A single changed component does not make the entire Initial Grade equal that score; all components contribute through the displayed weights.

## B. Ipakita ang attendance evidence — Teacher or Principal

1. Click **Attendance → Review daily attendance**.
2. Select **ML Presentation B39C4A** and a date within **September 18–November 17, 2026**, then click **Load attendance review**.
3. Show **Day classification** and each saved student status. Weekdays/weekends in this prepared example are an explicitly simulated calendar, not a claimed official school calendar. There are 0 / 6 / 12 recorded absences for Amara / Basil / Celia across the research window.
4. Para sa sariling test, choose a simulated school day, correct a student's status, enter **Basis / correction note**: `Research test: verified attendance correction.`, tick **I verified the day type, roster and attendance statuses.**, then click **Save attendance review**.
5. QR timestamps remain intact. A missing scan is **Unknown**, not automatically Absent. If any school-day status is Unknown, that learner is blocked from research analysis until reviewed. A reviewed absence cannot contradict a saved QR visit.

This review form does not trigger arrival/exit SMS. The existing QR time-in/time-out flow still sends its own separate attendance notifications.

## C. Run the trained ML — Principal account

Use **Principal / Super Admin** with the existing account/password.

1. Click **Early Warning**, select the **ML-B39C4A** class record for **Research Period 2**, then **Load results**. Direct link: `/early-warning/?book=4`.
2. Verify **Recorded research inputs**:

   | Learner | Verified absences | Previous grade % | Current grade % | Expected initial research signal |
   | --- | ---: | ---: | ---: | --- |
   | Amara Research Learner | 0 | 90 | 90 | Not flagged |
   | Basil Research Learner | 6 | 65 | 60 | For review |
   | Celia Research Learner | 12 | 45 | 40 | For review |

3. Expand **Source-dataset model evaluation** to show the actual saved training metrics above. Open **Open class record** if the prof wants to trace a grade input.
4. Tick **I reviewed the research attendance, grade percentages and source limitations.**
5. Click **Analyze verified inputs**. Wait for processing; do not repeatedly click. The frozen model computes the saved inputs, then the application saves three results and creates two review cases and two test-SMS outbox records for the original inputs.
6. Under **Saved model results**, expand **Attendance and grade inputs**. Show the same Student IDs, actual inputs, model version, threshold and result. Model scores are **uncalibrated signals**, not school-failure probability or accuracy.
7. Refresh or click **Load results**: results remain. Repeating unchanged analysis reuses results and does not send duplicate alerts. An accepted/uncertain old message is not automatically resent.
8. Click **Export model results CSV** and compare the IDs, context, model version and scores with the screen.

At implementation handoff this prepared class had **no predictions or SMS yet**, leaving its first analysis for you. If inputs are changed, expected signals may change; the system uses the model, not a hardcoded learner label. New inputs create a new saved result while retaining the old history.

The older **Open test records** button opens the existing **submission-only** OULAD model. Use the **ML-** research class above to demonstrate attendance and grade inputs.

## D. Verify SMS and record assistance

1. Principal: click **View interventions** (or the result's **Open case**).
2. Open Basil/Celia's case using **View case**.
3. Under **Record assistance / update case**, set **Assigned Guidance Staff** to the existing active Guidance account, **Status → In progress**, and **Follow up on** to today/tomorrow.
4. Enter **Action / follow-up note**: `Research presentation: reviewed saved attendance and assessments; planned learner support.` Click **Save case update**.
5. Click **SMS Notifications** in the Principal or ICT Coordinator sidebar. Verify each academic notification's recipient ends in **0709**, **Attempts: 1**, and delivery state. A failed/unreachable connection is not a successful SMS receipt. Confirm the actual message on the phone separately.
6. Sign in using the **Guidance Staff** account assigned in step 3. Click **Interventions → View case**. Save another note using **Save case update**. It must persist after refresh.
7. To demonstrate closure, select **Resolved**, enter a new action note and **Resolution**: `Research presentation: recorded the reviewed support outcome.`, then **Save case update**. This is a simulated support outcome, not a claim of actual counseling. Missing grades/model signals never make an automatic disciplinary decision.

Teachers can inspect their own referrals; Principal assigns cases; Guidance updates assigned cases. ICT manages technical SMS configuration without access to unrestricted academic records.

## E. Clean rehearsal tomorrow without deleting history

Principal **Early Warning → Research presentation setup**:

1. Check **Prepare a new research class; do not replace existing records.**
2. Click **Prepare research presentation**.
3. The new **ML Presentation …** section/subject contains the same simulated starting inputs and gets fresh Student IDs. The active official school year, old classes, grades, predictions and SMS history remain intact.
4. Use the new name/code in the steps above. Preparation itself does **not** send SMS or run predictions.

This allows a fresh first-analysis phone demonstration without disabling deduplication or deleting evidence. Do not present the software-generated presentation records as actual training/validation data.

## Jupyter output and another training run

Open [attendance_grade_research.ipynb](../ml_training/attendance_grade_research.ipynb) in VS Code, choose the Python kernel at **ml_training\.venv\Scripts\python.exe**, then **Run All**. It displays the source, actual metrics, confusion matrix and real inference examples without changing school data or sending SMS. The optional retraining switch defaults to False.

Terminal alternative (from the project root):

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\train_attendance_grade_research.py --archive 'C:\Users\Win11\Downloads\student+performance (2).zip'
```

A new experiment gets its own run folder with `REPORT.md`, `results.json`, `contract.json` and `model.joblib`. It does not automatically replace the reviewed model pinned in the web application. Repeating the same settings is not proof of improved performance.

## Grading policy and preserved records

The approved, verified [DO 015 s.2026 policy](DEPED_2026_POLICY.md) is a new scoped version. New ordinary Grades 4–10 records for SY 2026–2027 can use it; old gradebooks retain their old policy links, scores and results. The research ML does not substitute a provisional Initial Grade for an official DepEd training outcome. Existing quarterly/term grade labels and historical records stay available.
