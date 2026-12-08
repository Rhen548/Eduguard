(() => {
  document.querySelectorAll('[data-grade-form]').forEach(form => {
    const snapshot = () => JSON.stringify([...new FormData(form)].filter(([name]) => name !== 'csrfmiddlewaretoken'));
    const original = snapshot();
    let submitting = false;
    window.addEventListener('beforeunload', event => {
      if (!submitting && snapshot() !== original) { event.preventDefault(); event.returnValue = ''; }
    });
    form.addEventListener('submit', () => { submitting = true; });
    window.addEventListener('pageshow', () => { submitting = false; });
  });
})();
