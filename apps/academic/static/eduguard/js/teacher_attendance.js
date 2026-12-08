(() => {
    "use strict";
    const workspace = document.getElementById("attendance-workspace");
    if (!workspace) return;
    const clock = document.getElementById("attendance-clock");
    const liveStatus = document.getElementById("attendance-live-status");
    const clockFormat = new Intl.DateTimeFormat("en-PH", {timeZone: "Asia/Manila", year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit"});
    let serverEpoch = Date.parse(workspace.dataset.serverNow), syncedAt = performance.now();
    let livePromise, liveClosed = false, scanUnavailable = false;
    let onScanUnavailable = () => {};
    function syncClock(value) {
        const epoch = Date.parse(value);
        if (Number.isFinite(epoch)) { serverEpoch = epoch; syncedAt = performance.now(); }
    }
    function tickClock() {
        if (!Number.isFinite(serverEpoch)) return;
        const now = new Date(serverEpoch + performance.now() - syncedAt);
        clock.textContent = `${clockFormat.format(now)} PHT`;
        clock.dateTime = now.toISOString();
    }
    async function refreshRecords(force = false) {
        if (liveClosed || !workspace.dataset.section) return;
        if (livePromise) { await livePromise; if (!force || liveClosed) return; }
        livePromise = (async () => {
            const controller = new AbortController();
            const timeout = window.setTimeout(() => controller.abort(), 8000);
            try {
                const url = new URL(workspace.dataset.liveUrl, window.location.origin);
                url.searchParams.set("section", workspace.dataset.section);
                url.searchParams.set("date", workspace.dataset.date);
                url.searchParams.set("page", new URL(window.location.href).searchParams.get("page") || "1");
                const response = await fetch(url, {credentials: "same-origin", cache: "no-store", signal: controller.signal});
                if (response.redirected || [401, 403].includes(response.status)) {
                    liveClosed = true;
                    scanUnavailable = true;
                    liveStatus.textContent = "Live updates stopped. Reload and check your login or class assignment.";
                    onScanUnavailable(liveStatus.textContent);
                    return;
                }
                if (!response.ok) throw new Error("Live update failed");
                const data = await response.json();
                syncClock(data.server_now);
                tickClock();
                const html = new DOMParser().parseFromString(data.records_html, "text/html");
                const next = html.getElementById("attendance-records");
                const current = document.getElementById("attendance-records");
                if (!next || !current) throw new Error("Invalid live update");
                current.replaceWith(next);
                liveStatus.textContent = "Live · records update every 10 seconds";
                if (!data.can_scan && document.getElementById("teacher-scanner")) {
                    scanUnavailable = true;
                    onScanUnavailable("The Philippine calendar day has changed. Reload and select today's date before scanning.");
                }
            } catch (_) {
                if (!liveClosed) liveStatus.textContent = "Live update delayed. Retrying; displayed records may be out of date.";
            } finally { window.clearTimeout(timeout); }
        })().finally(() => { livePromise = null; });
        await livePromise;
    }
    tickClock();
    const clockTimer = window.setInterval(tickClock, 1000);
    const liveTimer = window.setInterval(() => { if (!document.hidden) void refreshRecords(); }, 10000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) void refreshRecords(); });
    window.addEventListener("pagehide", () => { liveClosed = true; window.clearInterval(clockTimer); window.clearInterval(liveTimer); });
    window.addEventListener("pageshow", event => { if (event.persisted) window.location.reload(); });
    if (!workspace.dataset.section) liveStatus.textContent = "Select an assigned class to view live records.";
    else window.setTimeout(() => { void refreshRecords(); }, 0);
    const panel = document.getElementById("teacher-scanner");
    if (!panel) return;
    const start = document.getElementById("attendance-start");
    const stop = document.getElementById("attendance-stop");
    const image = document.getElementById("attendance-image");
    const feedback = document.getElementById("attendance-feedback");
    const modes = [...panel.querySelectorAll('input[name="mode"]')];
    const csrf = panel.querySelector('input[name="csrfmiddlewaretoken"]').value;
    let scanner, running = false, working = false, starting = false, closed = false;
    let cameraKey = "", cameraSeenAt = 0;
    function say(message, error = false, result = "info") {
        feedback.textContent = message;
        feedback.dataset.error = String(error);
        feedback.dataset.result = result;
    }
    function controls() {
        start.disabled = running || working || starting || scanUnavailable;
        stop.disabled = !running || working || starting;
        image.disabled = working || running || starting || scanUnavailable;
        modes.forEach(mode => mode.disabled = working || starting || scanUnavailable);
    }
    function reader() {
        if (!window.Html5Qrcode) throw new Error("The QR scanner could not load. Refresh this page and try again.");
        if (!scanner) scanner = new Html5Qrcode("attendance-reader", {
            formatsToSupport: [Html5QrcodeSupportedFormats.QR_CODE], verbose: false,
        });
        return scanner;
    }
    onScanUnavailable = message => {
        say(message, true);
        controls();
        if (running && !starting) scanner.stop().then(() => { running = false; controls(); }).catch(() => {});
    };
    async function record(text) {
        if (working || closed || scanUnavailable) return;
        const mode = modes.find(input => input.checked).value;
        if (!/^EDUGUARD-STUDENT:[0-9a-f-]{36}$/.test(text)) {
            say("This is not an EduGuard student QR card.", true);
            return;
        }
        working = true;
        controls();
        say("Recording attendance…");
        const controller = new AbortController();
        const requestTimeout = window.setTimeout(() => controller.abort(), 15000);
        try {
            const response = await fetch(panel.dataset.endpoint, {
                method: "POST", credentials: "same-origin", redirect: "error",
                signal: controller.signal,
                headers: {"Content-Type": "application/json", "X-CSRFToken": csrf},
                body: JSON.stringify({qr: text, action: mode, section: panel.dataset.section, date: panel.dataset.date}),
            });
            if (!response.headers.get("content-type")?.includes("application/json")) {
                throw new Error("Your session or security token may have expired. Refresh and sign in again.");
            }
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || "Attendance could not be recorded.");
            const formatTime = value => new Date(value).toLocaleString("en-PH", {
                timeZone: "Asia/Manila", year: "numeric", month: "short", day: "numeric",
                hour: "numeric", minute: "2-digit", second: "2-digit",
            });
            const label = mode === "time_in" ? "Time-in" : "Time-out";
            const savedTime = formatTime(result.recorded_at);
            if (workspace.dataset.gate === "true") {
                say(`${label} ${result.duplicate ? "already recorded" : "saved"} — ${result.student}. Recorded at: ${savedTime} PHT. Email: ${result.email_status}.`, false, "saved");
            } else {
                say(`${label} ${result.updated ? "updated" : "saved"} — ${result.student}. Recorded at: ${savedTime} PHT.${result.reopened ? " New arrival recorded; waiting for a new time-out. Previous times are retained in the audit history." : ""}`, false, "saved");
            }
            await refreshRecords(true);
        } catch (error) {
            say(error.message === "Failed to fetch" || error instanceof TypeError || error.name === "AbortError"
                ? (workspace.dataset.gate === "true" ? "The result could not be confirmed. Check saved gate records before retrying; repeated scans do not resend email." : "The result could not be confirmed. Check the saved records before retrying; a new scan updates the attendance time.")
                : error.message, true);
        } finally {
            window.clearTimeout(requestTimeout);
            working = false;
            controls();
        }
    }
    start.addEventListener("click", async () => {
        if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
            say("Camera access requires HTTPS or localhost. Use Scan QR image, or open the site through HTTPS on your phone.", true);
            return;
        }
        cameraKey = "";
        starting = true;
        controls();
        try {
            await reader().start({facingMode: "environment"}, {fps: 8, qrbox: (width, height) => {
                const size = Math.floor(Math.min(width, height) * .7);
                return {width: size, height: size};
            }}, text => {
                const key = `${modes.find(input => input.checked).value}:${text}`;
                const at = performance.now();
                const held = key === cameraKey && at - cameraSeenAt < 2000;
                if (key === cameraKey) cameraSeenAt = at;
                if (held || working || starting || closed || scanUnavailable) return;
                cameraKey = key;
                cameraSeenAt = at;
                void record(text);
            }, () => {});
            running = true;
            if (closed || scanUnavailable) { await scanner.stop(); running = false; }
            else say("Camera ready. Present the student's QR card.");
        } catch (_) {
            say("Camera unavailable. Allow camera permission, close other camera apps, or use Scan QR image.", true);
        } finally {
            starting = false;
            controls();
        }
    });
    stop.addEventListener("click", async () => {
        starting = true;
        controls();
        try { await scanner.stop(); running = false; say("Camera stopped."); }
        catch (_) { say("The camera could not stop cleanly. Refresh the page to release it.", true); }
        finally { starting = false; controls(); }
    });
    image.addEventListener("change", async () => {
        const file = image.files[0];
        if (!file || working || running) return;
        if (file.size > 10 * 1024 * 1024 || !["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
            say("Choose a PNG, JPEG, or WebP QR image up to 10 MB.", true);
            image.value = "";
            return;
        }
        starting = true;
        controls();
        try {
            const text = await reader().scanFile(file, true);
            await record(text);
        } catch (_) { say("No readable QR code was found. Use a clear image downloaded from Student QR cards.", true); }
        finally { image.value = ""; starting = false; controls(); }
    });
    window.addEventListener("pagehide", () => {
        closed = true;
        if (running) scanner.stop().catch(() => {});
    });
    controls();
})();
