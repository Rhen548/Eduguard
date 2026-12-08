(() => {
    "use strict";
    const deadline = document.getElementById("id_deadline");
    if (deadline) {
        const serverNow = Number(deadline.dataset.serverNow);
        const started = performance.now();
        const original = deadline.dataset.originalDeadline || "";
        const formatter = new Intl.DateTimeFormat("en-CA", {
            timeZone: "Asia/Manila", year: "numeric", month: "2-digit", day: "2-digit",
            hour: "2-digit", minute: "2-digit", hourCycle: "h23",
        });
        function updateDeadline() {
            if (!Number.isFinite(serverNow)) return;
            const now = serverNow + performance.now() - started;
            const nextMinute = new Date((Math.floor(now / 60000) + 1) * 60000);
            const parts = Object.fromEntries(formatter.formatToParts(nextMinute).map(part => [part.type, part.value]));
            const minimum = `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
            const unchanged = original && deadline.value === original;
            deadline.min = unchanged && original < minimum ? original : minimum;
            deadline.setCustomValidity(deadline.value && !unchanged && deadline.value < minimum
                ? "Set a future date and time for the deadline (Philippine time)." : "");
        }
        deadline.addEventListener("input", updateDeadline);
        deadline.addEventListener("focus", updateDeadline);
        deadline.form.addEventListener("submit", event => {
            updateDeadline();
            if (!deadline.checkValidity()) {
                event.preventDefault();
                deadline.reportValidity();
            }
        });
        updateDeadline();
        window.setInterval(updateDeadline, 30000);
    }
    const section = document.getElementById("id_section");
    const data = document.getElementById("schedule-teacher-sections");
    const message = document.getElementById("schedule-teacher-message");
    if (!section || !data || !message) return;
    const teacherSections = JSON.parse(data.textContent);
    const options = [...document.querySelectorAll(".lesson-teacher-option")];
    function filterTeachers() {
        let count = 0;
        options.forEach(option => {
            const input = option.querySelector('input[type="checkbox"]');
            const allowed = (teacherSections[input.value] || []).some(id => String(id) === section.value);
            option.hidden = !allowed;
            input.disabled = !allowed;
            if (!allowed) input.checked = false;
            if (allowed) count += 1;
        });
        message.textContent = !section.value ? "Choose a section to see its assigned teachers."
            : count ? `${count} assigned teacher${count === 1 ? "" : "s"} available. Check at least one.`
                : "No active teachers are assigned to this section. Add an adviser or teaching assignment in School Setup first.";
    }
    section.addEventListener("change", filterTeachers);
    filterTeachers();
})();
