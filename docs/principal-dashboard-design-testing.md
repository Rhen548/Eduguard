# Principal Dashboard design and chart testing

This change applies the approved navy/teal, campus-photo dashboard design only to the Principal Dashboard. The ICT and Teacher dashboards and other Principal module pages retain their existing presentation. The original dashboard controls, destinations, summaries, module-readiness sections, oversight controls and recent activity remain available.

Charts are rendered from the existing database using SVG and CSS. There are no new database tables, migrations, external chart services or chart-specific save operations. Refreshing or using the existing filters reads current records.

## Open and filter the dashboard

1. Sign in using your existing **Principal / Super Admin** account.
2. Click **Dashboard** in the sidebar, then press **Ctrl + F5** once to load the new stylesheet.
3. Under **School year**, select **2026-2027**.
4. Under **Attendance date (Philippine time)**, select **13 November 2026**.
5. Click **Load summary**.

For the existing demonstration records inspected during implementation, this date has **2 time-in records** and **1 completed time-out**. If you have since added or edited records through their existing workflows, the dashboard should reflect those changes.

The line graph covers the selected date and the preceding six dates. Its selected-date links open **Attendance** with the same school year and date. Zero scans means no recorded scans; it does not classify anyone as absent.

## Check each chart against its source

- **Attendance records:** the seven daily counts come from saved attendance records and their original recorded sections. The graph does not move historical scans when a student's current section changes. Select **14 November 2026** and click **Load summary** to compare with the original mockup's range, 08–14 November.
- **Requirement submissions:** compare Submitted, Pending and Missing with **Requirements** for the selected school year. The inspected DEMO snapshot contained **2 Submitted, 0 Pending and 1 Missing**. The date filter changes attendance, not school-year requirement totals.
- **Lesson-plan review:** compare review statuses with **Lesson Plans**. The inspected snapshot contained **3 Approved and 1 Needs Revision**. Submitted and For Review also appear when saved plans have those statuses. No submissions produces an empty-state message.
- **Grade Management:** counts still come from the existing versioned grade results. Its two **Open records** links retain their original destinations. Missing Quarterly Grades remain unavailable rather than failing.

## Existing controls and smaller screens

- Click **Reports**, **Submission schedules**, and **Review lesson plans**. Each should open the same existing page as before.
- Scroll below the chart area. **More school records**, **Module readiness**, **Instructional monitoring**, **School oversight**, and **Recent administrator activity** are retained.
- Change the school year and click **Load summary**. All charts and totals should follow the chosen scope; **Reports** should carry the same filters.
- On a narrow screen, the chart panels stack and the navigation menu uses the existing menu button. The attendance chart can scroll inside its own region when needed; it should not make the whole page wider.
- Open another Principal module, and separately check the ICT or Teacher dashboard. The Principal Dashboard stylesheet should not be applied there.

Implementation validation includes chart aggregation, empty and invalid filters, historical section preservation, role restrictions, read-only GET behavior, and a before/after comparison of existing page controls and saved database records.

The completed check passed 419 automated tests. A browser check of the rendered read-only dashboard at 1440×1200 and 390×844 found no page overflow, JavaScript exceptions, missing assets or missing icon references. The existing mobile menu opened and closed correctly. Browser preview images are saved in `docs/ui-previews/principal-dashboard/`; the browser preview does not change login sessions or database records.

## Module readiness visual refresh

The separately approved Module readiness update keeps the existing six module destinations in a three-column, two-row desktop layout. It adds module icons, subtle mint accents and aligned Open buttons without module status badges or group headings. Availability limitations remain in the descriptions. Other dashboard sections keep their existing styling and controls.

1. Sign in as **Principal / Super Admin**, click **Dashboard**, and press **Ctrl + F5**.
2. Scroll to **Module readiness**. Check the top row: **Attendance**, **Grade Management**, **Lesson Plans**. The second row is **Requirements**, **Early Warning**, **Interventions**.
3. Verify there are no Connected/Pending status labels. Click each existing **Open Attendance**, **Open Grade Management**, **Open Lesson Plans**, **Open Requirements**, **Open Early Warning**, and **Open Interventions** button. They retain their original pages and permissions.
4. Check **Instructional monitoring** directly below the cards and the dashboard charts above them. Their existing controls remain available.
5. On smaller screens the cards become two columns, then one column. Buttons and descriptions should fit without widening the page.

This visual-only update passed 32 existing dashboard/Principal/admin-interface tests and browser checks at widths of 1440, 1366, 900 and 390 pixels. A before/after comparison found unchanged controls across 12 pages and unchanged saved records across 38 database models. No backend logic or model changes were required. Preview images are in `docs/ui-previews/module-readiness/`.

## School oversight and recent activity update (15 November 2026)

The approved lower-dashboard design uses one white oversight panel, teal icons and the same three existing actions. Recent administrator activity retains its four columns and the latest 12 authorized entries, with separate date/time, account initials and shorter previews of long messages. Hover or focus an Action cell to read its original complete message. Printing also includes the full message. All user-provided audit text remains escaped.

To test:

1. Sign in as **Principal / Super Admin**, click **Dashboard**, then press **Ctrl + F5**.
2. Scroll to **School oversight**. Click **Manage administrators**, return to **Dashboard**, click **Review activity**, return, then click **Open advanced controls**. Each opens its existing authorized screen.
3. Return to **Dashboard** and scroll to **Recent administrator activity**. Check **WHEN**, **ACCOUNT**, **RECORD**, and **ACTION**. Hover over an Action cell with a long message, or reach it with **Tab**. The full original action should appear.
4. Narrow the browser window. The oversight items stack; the activity table scrolls within its own panel. The page itself should fit the viewport.
5. Check the existing charts, filters and module links. The Attendance and Interventions descriptions now reuse the current backend descriptions instead of older unavailable-feature text. The ICT and Teacher dashboards keep their previous presentation.

Principal audit fixes included in this update:

- An invalid Early Warning class selection now shows a validation error with no unfiltered results.
- Early Warning verifies the prediction, snapshot and source state before exporting. A failed integrity check produces a clear HTTP 409 response instead of an unhandled server error or partial CSV. The overview identifies excluded results; saved records remain intact. Corrupt-record checks were performed only in the isolated test database.

Validation completed:

- **508 automated tests passed** with `config.test_settings` (in-memory SQLite; no real SMS sending).
- **88 read-only Principal page/form views** returned no server errors.
- Browser checks passed for Principal and ICT dashboards at **1600, 1366, 900 and 390 px**, including keyboard access and print visibility. No page overflow, JavaScript exceptions or missing resources were found.
- Before/after fingerprints matched across **all 50 MySQL tables** and **all 12 saved model artifacts**. No migrations or school-record changes were made.
- Preview images: `docs/ui-previews/principal-oversight/`.

The separately paused next task remains **free SMS gateway connection and an actual phone-receipt test**.

