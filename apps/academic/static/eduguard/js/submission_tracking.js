(() => {
  document.querySelectorAll('[data-submission-cell]').forEach(cell => {
    const status = cell.querySelector('[data-submission-status]');
    if (!status) return;
    const dateLabel = cell.querySelector('[data-submission-date]');
    const asofLabel = cell.querySelector('[data-submission-asof]');
    function sync(clearIrrelevant = false) {
      [[dateLabel, status.value === 'SUBMITTED'], [asofLabel, status.value === 'NOT_SUBMITTED']].forEach(([label, relevant]) => {
        if (!label) return;
        const input = label.querySelector('input');
        label.hidden = !relevant;
        input.required = relevant;
        if (!relevant && clearIrrelevant) input.value = '';
      });
    }
    sync();
    status.addEventListener('input', () => sync(true));
    status.addEventListener('change', () => sync(true));
  });
})();
