(() => {
    const display = document.getElementById("lockout-countdown");
    const note = document.getElementById("lockout-timer-note");

    if (!display) return;

    const seconds = Number(display.dataset.seconds);
    if (!Number.isFinite(seconds) || seconds < 0) return;

    const deadline = Date.now() + seconds * 1000;

    const update = () => {
        const remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
        const minutes = Math.floor(remaining / 60);
        const rest = remaining % 60;
        display.textContent = `${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;

        if (remaining === 0) {
            if (note) note.textContent = "You may try signing in again. If access is still restricted, follow the updated lockout message.";
            clearInterval(interval);
        }
    };

    const interval = setInterval(update, 1000);
    update();
})();
