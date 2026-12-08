(() => {
    "use strict";
    const button = document.querySelector("[data-unlock-resend]");
    if (!button) return;
    const seconds = Number(button.dataset.seconds);
    if (!Number.isFinite(seconds) || seconds <= 0) { button.disabled = false; return; }
    const deadline = Date.now() + seconds * 1000;
    const update = () => {
        const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
        button.disabled = left > 0;
        button.textContent = "Request a new unlock code" + (left ? ` (${left}s)` : "");
        if (!left) clearInterval(timer);
    };
    const timer = setInterval(update, 1000);
    update();
})();
