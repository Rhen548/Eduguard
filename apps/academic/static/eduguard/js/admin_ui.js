(() => {
    "use strict";
    if (!document.body.classList.contains("admin-interface")) return;

    const errorSummary = document.querySelector("[data-form-errors]");
    if (errorSummary) {
        document.querySelectorAll(".admin-form [autofocus]").forEach(field => field.removeAttribute("autofocus"));
        errorSummary.focus();
    }
    document.querySelectorAll("form[data-confirm]").forEach(form => {
        form.addEventListener("submit", event => {
            if (!window.confirm(form.dataset.confirm)) event.preventDefault();
        });
    });

    const shell = document.getElementById("shell");
    const sidebar = document.getElementById("sidebar");
    const toggle = document.getElementById("menuToggle");
    if (!shell || !sidebar || !toggle) return;
    const mobile = window.matchMedia("(max-width: 1000px)");
    const syncMenu = () => {
        const open = mobile.matches && shell.classList.contains("sidebar-open");
        toggle.setAttribute("aria-expanded", String(open));
        sidebar.inert = mobile.matches && !open;
        if (!mobile.matches || open) {
            const viewport = sidebar.querySelector(".side-content");
            const active = sidebar.querySelector(".nav-link.active");
            if (viewport && active) {
                const container = viewport.getBoundingClientRect();
                const link = active.getBoundingClientRect();
                if (link.top < container.top || link.bottom > container.bottom) {
                    viewport.scrollTop += link.top - container.top - (container.height - link.height) / 2;
                }
            }
        }
    };
    new MutationObserver(syncMenu).observe(shell, {attributes: true, attributeFilter: ["class"]});
    mobile.addEventListener("change", () => {
        shell.classList.remove("sidebar-open");
        syncMenu();
    });
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && mobile.matches && shell.classList.contains("sidebar-open")) {
            shell.classList.remove("sidebar-open");
            syncMenu();
            toggle.focus();
        }
    });
    syncMenu();
})();
