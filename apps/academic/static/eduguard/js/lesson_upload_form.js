(() => {
    "use strict";
    const select = document.getElementById("id_schedule_assignment");
    const data = document.getElementById("lesson-upload-schedules");
    if (!select || !data) return;
    const schedules = JSON.parse(data.textContent);
    select.addEventListener("change", () => {
        const schedule = schedules[select.value];
        const marker = document.getElementById("id_schedule_version");
        marker.value = schedule ? schedule.version : "";
        if (!schedule) return;
        for (const name of ["title", "section", "subject", "coverage"]) {
            document.getElementById("id_" + name).value = schedule[name];
        }
    });
})();
