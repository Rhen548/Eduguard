(() => {
    "use strict";
    const root = document.getElementById("principal-attendance");
    if (!root) return;
    const clock = document.getElementById("pa-clock");
    const status = document.getElementById("pa-live-status");
    const formatter = new Intl.DateTimeFormat("en-PH", {timeZone: "Asia/Manila", year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit"});
    let epoch = Date.parse(root.dataset.serverNow), anchor = performance.now(), busy = false, stopped = false;
    function tick() { if (Number.isFinite(epoch)) clock.textContent = `${formatter.format(new Date(epoch + performance.now() - anchor))} PHT`; }
    async function refresh() {
        if (busy || stopped || document.hidden || !root.dataset.liveUrl) return;
        busy = true;
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 8000);
        try {
            const response = await fetch(root.dataset.liveUrl, {credentials: "same-origin", cache: "no-store", signal: controller.signal});
            if (response.redirected || [401, 403].includes(response.status)) {
                stopped = true;
                status.textContent = "Live updates stopped. Reload and sign in again.";
                document.getElementById("pa-records").textContent = "Attendance records hidden because access expired.";
                return;
            }
            if (!response.ok) throw new Error("Refresh failed");
            const data = await response.json();
            const html = new DOMParser().parseFromString(data.html, "text/html");
            const next = html.getElementById("pa-records");
            if (!next) throw new Error("Invalid response");
            document.getElementById("pa-records").replaceWith(next);
            const server = Date.parse(data.server_now);
            if (Number.isFinite(server)) { epoch = server; anchor = performance.now(); tick(); }
            status.textContent = "Live · saved records refresh every 10 seconds";
        } catch (_) { if (!stopped) status.textContent = "Update delayed. Retrying; displayed records may be out of date."; }
        finally { busy = false; window.clearTimeout(timeout); }
    }
    tick();
    const clockTimer = window.setInterval(tick, 1000);
    const refreshTimer = window.setInterval(refresh, 10000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) void refresh(); });
    window.addEventListener("pagehide", () => { stopped = true; window.clearInterval(clockTimer); window.clearInterval(refreshTimer); });
    window.addEventListener("pageshow", event => { if (event.persisted) window.location.reload(); });
})();
