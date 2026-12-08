(() => {
  const metadata = JSON.parse(document.getElementById('gw-metadata')?.textContent || '{}');
  const year = document.getElementById('id_school_year'), grade = document.getElementById('id_grade');
  const section = document.getElementById('id_section'), period = document.getElementById('id_period');
  function filterOptions(select, records, matches) {
    if (!select) return;
    [...select.options].forEach(option => {
      if (!option.value) return;
      const record = records.find(item => String(item.id) === option.value);
      option.hidden = !record || !matches(record);
      option.disabled = option.hidden;
      if (option.selected && option.hidden) select.value = '';
    });
  }
  function filterClasses() {
    filterOptions(section, metadata.sections || [], item => (!year.value || String(item.school_year_id) === year.value) && (!grade.value || String(item.grade_level_id) === grade.value));
    filterOptions(period, metadata.periods || [], item => !year.value || String(item.school_year_id) === year.value);
    if (period) {
      const available = [...period.options].some(option => option.value && !option.disabled);
      const notice = document.getElementById('gw-period-notice');
      if (notice) notice.hidden = available;
      const placeholder = [...period.options].find(option => !option.value);
      if (placeholder) placeholder.textContent = available ? 'Select grading period' : 'No grading periods configured';
    }
  }
  if (year && grade) { year.addEventListener('change', filterClasses); grade.addEventListener('change', filterClasses); filterClasses(); }
  const form = document.getElementById('gw-record');
  document.querySelector('[data-print]')?.addEventListener('click', () => window.print());
  const tabs = [...document.querySelectorAll('[data-grade-tab]')];
  function destination(link) {
    const url = new URL(link.href, window.location.href);
    const filters = document.querySelector('.gw-filters');
    if (filters) {
      const values = new FormData(filters);
      const keys = ['school_year','grade','section','subject','period'];
      keys.forEach(key => url.searchParams.set(key, values.get(key) || ''));
      const sameRecord = keys.every(key => String(metadata.selection?.[key] ?? '') === String(values.get(key) || ''));
      ['component', 'student', 'q'].forEach(key => {
        const current = new URL(window.location.href).searchParams.get(key);
        if (sameRecord && current !== null) url.searchParams.set(key, current);
        else if (!sameRecord) url.searchParams.delete(key);
      });
      if (sameRecord && metadata.page > 1) url.searchParams.set('page', metadata.page);
      else url.searchParams.delete('page');
      if (keys.every(key => values.get(key))) {
        url.pathname = filters.getAttribute('action');
        url.searchParams.set('load', '1');
      } else {
        url.pathname = filters.getAttribute('action');
        url.searchParams.delete('load');
      }
    }
    url.searchParams.delete('saved');
    return url;
  }
  const studentRows = [...document.querySelectorAll('[data-grade-student-row]')];
  const componentButtons = [...document.querySelectorAll('[data-grade-component]')];
  let activeComponent = metadata.component, selectedRow = null;
  function rememberSelection() {
    const url = new URL(window.location.href);
    if (activeComponent) url.searchParams.set('component', activeComponent);
    if (selectedRow) url.searchParams.set('student', selectedRow.dataset.gradeStudentRow);
    window.history.replaceState(null, '', url);
  }
  function completionSummary() {
    const complete = studentRows.filter(row => row.querySelector(`[data-component-status="${activeComponent}"]`)?.dataset.complete === 'true').length;
    const summary = document.querySelector('[data-grade-completion]');
    if (summary) summary.textContent = `This page: ${complete} complete · ${studentRows.length - complete} incomplete`;
  }
  function showComponent(code, remember = true) {
    if (!componentButtons.some(button => button.dataset.gradeComponent === code)) return;
    activeComponent = code;
    componentButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.gradeComponent === code)));
    document.querySelectorAll('[data-grade-column]').forEach(cell => { cell.hidden = cell.dataset.gradeColumn !== code; });
    document.querySelectorAll('input[name="component"]').forEach(input => { input.value = code; });
    document.querySelectorAll('[data-grade-add-assessment]').forEach(link => {
      const url = new URL(link.href, window.location.href); url.searchParams.set('category', code); link.href = url;
    });
    completionSummary();
    if (remember) rememberSelection();
  }
  function updateInspector() {
    if (!selectedRow) return;
    const assign = (selector, value) => { const node = document.querySelector(selector); if (node) node.textContent = value; };
    assign('[data-inspector-name]', selectedRow.dataset.studentName);
    assign('[data-inspector-lrn]', selectedRow.dataset.studentLrn);
    assign('[data-inspector-initials]', selectedRow.dataset.studentInitials);
    for (const code of Object.keys(metadata.weights || {})) {
      const weighted = selectedRow.querySelector(`[data-component-weighted="${code}"]`)?.dataset.value || '';
      const percentage = selectedRow.querySelector(`[data-component-percentage="${code}"]`)?.dataset.value || '';
      assign(`[data-inspector-weighted="${code}"]`, weighted || '—');
      assign(`[data-inspector-percentage="${code}"]`, percentage ? percentage + '%' : '—');
      const bar = document.querySelector(`[data-inspector-bar="${code}"]`);
      if (bar) {
        const number = Math.max(0, Math.min(100, Number(percentage) || 0));
        bar.querySelector('i').style.width = number + '%';
        if (percentage) bar.setAttribute('aria-valuenow', number); else bar.removeAttribute('aria-valuenow');
        bar.setAttribute('aria-valuetext', percentage ? percentage + '%' : 'Incomplete score record');
      }
    }
    const initial = selectedRow.querySelector('.gw-result')?.textContent.trim() || 'Incomplete';
    const quarter = selectedRow.querySelector('.gw-quarter')?.textContent.trim() || 'Pending';
    assign('[data-inspector-initial]', initial.replace(' (preview)', ''));
    assign('[data-inspector-quarter]', quarter === 'Pending' ? '—' : quarter.replace(' (preview)', ''));
    const complete = metadata.kindergarten
      ? selectedRow.querySelector('[data-component-status="KD"]')?.dataset.complete === 'true'
      : !isNaN(Number(initial.replace(' (preview)', '')));
    assign('[data-inspector-status]', (selectedRow.dataset.preview === 'true' ? 'Unsaved preview · ' : '') +
      (metadata.kindergarten ? (complete ? 'Observations complete' : 'Incomplete observations') : complete ? 'Assessment scores complete' : 'Incomplete assessment scores'));
  }
  function selectStudent(row, remember = true) {
    if (!row) return;
    selectedRow = row;
    studentRows.forEach(item => {
      item.classList.toggle('is-selected', item === row);
      item.querySelector('[data-grade-student]')?.setAttribute('aria-pressed', String(item === row));
    });
    document.querySelectorAll('input[name="student"]').forEach(input => { input.value = row.dataset.gradeStudentRow; });
    updateInspector();
    if (remember) rememberSelection();
  }
  componentButtons.forEach(button => button.addEventListener('click', () => showComponent(button.dataset.gradeComponent)));
  studentRows.forEach(row => {
    row.querySelector('[data-grade-student]')?.addEventListener('click', () => selectStudent(row));
    row.addEventListener('focusin', event => { if (event.target.matches('[data-score]')) selectStudent(row); });
  });
  showComponent(activeComponent, false);
  selectStudent(studentRows.find(row => row.dataset.gradeStudentRow === String(metadata.student)) || studentRows[0], false);
  if (!form || !form.querySelector('[data-grade-save]')) {
    tabs.forEach(link => link.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
      event.preventDefault(); window.location.assign(destination(link));
    }));
    return;
  }
  const dirty = new Map(), originals = new Map();
  let deliberateNavigation = false;
  function fraction(value) {
    const match = String(value).match(/^(\d+)(?:\.(\d*))?(?:e([+-]?\d+))?$/i);
    if (!match) throw new Error('Invalid decimal');
    const exponent = Number(match[3] || 0) - (match[2] || '').length;
    if (Math.abs(exponent) > 100) throw new Error('Save to compute this policy');
    const number = BigInt(match[1] + (match[2] || ''));
    return exponent >= 0 ? [number * 10n ** BigInt(exponent), 1n] : [number, 10n ** BigInt(-exponent)];
  }
  function add(a, b) {
    let x = a[1], y = b[1];
    while (y) { const remainder = x % y; x = y; y = remainder; }
    return [a[0] * (b[1] / x) + b[0] * (a[1] / x), (a[1] / x) * b[1]];
  }
  function initialGrade(scores) {
    let total = [0n, 1n];
    for (const [category, weight] of Object.entries(metadata.weights || {})) {
      const tasks = scores.filter(score => score.dataset.category === category);
      if (!tasks.length || tasks.some(score => score.value === '' || !score.validity.valid)) return null;
      const earned = tasks.reduce((sum, score) => add(sum, fraction(score.value)), [0n, 1n]);
      const maximum = tasks.reduce((sum, score) => add(sum, fraction(score.max)), [0n, 1n]);
      const componentWeight = fraction(weight);
      total = add(total, [earned[0] * maximum[1] * componentWeight[0], earned[1] * maximum[0] * componentWeight[1]]);
    }
    // Exact rational arithmetic, rounded half-up, matching the server's Decimal result.
    const cents = (total[0] * 200n + total[1]) / (2n * total[1]);
    return `${cents / 100n}.${String(cents % 100n).padStart(2, '0')}`;
  }
  function roundedFraction(value) {
    const cents = (value[0] * 200n + value[1]) / (2n * value[1]);
    return `${cents / 100n}.${String(cents % 100n).padStart(2, '0')}`;
  }
  function refreshComponentTotals(row) {
    const scores = [...row.querySelectorAll('[data-kind="value"]')];
    for (const code of (metadata.kindergarten ? ['KD'] : Object.keys(metadata.weights || {}))) {
      const tasks = metadata.kindergarten ? [...row.querySelectorAll('[data-kind="rating"]')] : scores.filter(score => score.dataset.category === code);
      const missing = tasks.filter(score => metadata.kindergarten
        ? !(metadata.kindergarten_ratings || []).includes(score.value.trim())
        : score.value === '' || !score.validity.valid).length;
      let complete = !!tasks.length && !missing;
      let earned = '', maximum = '', percentage = '', weighted = '';
      if (complete && !metadata.kindergarten) {
        try {
          const numerator = tasks.reduce((sum, score) => add(sum, fraction(score.value)), [0n, 1n]);
          const denominator = tasks.reduce((sum, score) => add(sum, fraction(score.max)), [0n, 1n]);
          const weight = fraction(metadata.weights[code]);
          earned = roundedFraction(numerator); maximum = roundedFraction(denominator);
          percentage = roundedFraction([numerator[0] * denominator[1] * 100n, numerator[1] * denominator[0]]);
          weighted = roundedFraction([numerator[0] * denominator[1] * weight[0], numerator[1] * denominator[0] * weight[1]]);
        } catch { complete = false; }
      }
      const total = row.querySelector(`[data-component-total="${code}"]`);
      if (total) total.textContent = complete ? `${earned} / ${maximum}` : '—';
      for (const [kind, value] of [['percentage', percentage], ['weighted', weighted]]) {
        const cell = row.querySelector(`[data-component-${kind}="${code}"]`);
        if (cell) { cell.dataset.value = complete ? value : ''; cell.textContent = complete ? value + (kind === 'percentage' ? '%' : '') : '—'; }
      }
      const cell = row.querySelector(`[data-component-status="${code}"]`);
      if (cell) {
        cell.dataset.complete = String(complete);
        const badge = cell.querySelector('span'); badge.classList.toggle('is-incomplete', !complete);
        badge.textContent = !tasks.length ? 'No assessments' : complete ? 'Complete' : missing ? `${missing} missing` : 'Review scores';
      }
    }
    completionSummary(); updateInspector();
  }
  form.querySelectorAll('[data-score]').forEach(input => {
    originals.set(input, input.value);
    const trackChange = () => {
      const id = Number(input.dataset.score);
      const siblings = [...form.querySelectorAll(`[data-score="${id}"]`)];
      if (siblings.every(i => i.value === originals.get(i))) dirty.delete(id);
      else {
        const item = {id};
        siblings.forEach(i => { item[i.dataset.kind] = i.value; });
        dirty.set(id, item);
      }
      document.getElementById('gw-feedback').textContent = dirty.size ? (metadata.kindergarten ? 'Unsaved observation changes. Save changes to store them.' : 'Unsaved score or submission changes. Save Record to store them.') : '';
      const row = input.closest('tr');
      row.dataset.preview = String([...row.querySelectorAll('[data-score]')].some(item => dirty.has(Number(item.dataset.score))));
      if (input.dataset.kind !== 'value') { refreshComponentTotals(row); return; }
      const scores = [...row.querySelectorAll('[data-kind="value"]')];
      if (!scores.length) return;
      let result;
      try { result = initialGrade(scores); }
      catch { row.querySelector('.gw-result').textContent = 'Save changes to compute'; row.querySelector('.gw-quarter').textContent = 'Pending'; row.lastElementChild.textContent = 'Unsaved changes'; refreshComponentTotals(row); return; }
      const complete = result !== null;
      row.querySelector('.gw-result').textContent = complete ? result + ' (preview)' : 'Incomplete';
      const initial = Number(result);
      const thresholds = (metadata.transmutation || []).filter(item => Number(item.minimum) <= initial);
      row.querySelector('.gw-quarter').textContent = complete && thresholds.length ? thresholds.at(-1).grade + ' (preview)' : 'Pending';
      row.lastElementChild.textContent = !complete ? 'Incomplete' : !thresholds.length ? 'Policy pending' : Number(thresholds.at(-1).grade) >= metadata.passing ? 'Passed (preview)' : 'Did not meet passing grade (preview)';
      refreshComponentTotals(row);
    };
    input.addEventListener('input', trackChange);
    input.addEventListener('change', trackChange);
  });
  window.addEventListener('beforeunload', event => {
    if (dirty.size && !deliberateNavigation) { event.preventDefault(); event.returnValue = ''; }
  });
  let saving = false;
  const recordingNote = document.getElementById('gw-reason');
  recordingNote.addEventListener('input', () => recordingNote.setCustomValidity(''));
  async function savePending(target = null) {
    if (saving) return;
    const status = document.getElementById('gw-feedback');
    if (!dirty.size) { if (target) window.location.assign(target); else status.textContent = metadata.kindergarten ? 'No observation changes to save.' : 'No score or submission changes to save.'; return; }
    const invalid = [...form.querySelectorAll('[data-score]')].find(input => !input.validity.valid);
    if (invalid) { showComponent(invalid.closest('[data-grade-column]')?.dataset.gradeColumn); selectStudent(invalid.closest('[data-grade-student-row]')); invalid.closest('details')?.setAttribute('open', ''); invalid.reportValidity(); status.textContent = 'Correct invalid scores or submission dates before switching tabs or saving.'; return; }
    if (!target && !recordingNote.value.trim()) {
      recordingNote.setCustomValidity('Enter a recording / correction note before saving.');
      recordingNote.reportValidity();
      status.textContent = 'Enter a recording / correction note before saving.';
      return;
    }
    saving = true;
    status.textContent = 'Saving changes...';
    form.setAttribute('aria-busy', 'true');
    const controls = [...form.querySelectorAll('input,textarea,select,button')].filter(control => !control.disabled);
    controls.forEach(control => { control.disabled = true; });
    try {
      const response = await fetch(form.dataset.url, {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json', 'X-CSRFToken':form.querySelector('[name="csrfmiddlewaretoken"]').value}, body:JSON.stringify({version:Number(form.dataset.version),reason:recordingNote.value.trim() || 'Saved Grade Management scores and submission updates before navigation.',changes:[...dirty.values()]})});
      if (!response.headers.get('content-type')?.includes('application/json')) {
        throw new Error(response.redirected || response.status === 401 || response.status === 403
          ? 'Your session or access could not be verified. Sign in again before saving.'
          : 'The server could not confirm the save. Your edits remain on this page; try again.');
      }
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Unable to save. Please review your entries.');
      if (!Number.isSafeInteger(data.version) || !Number.isSafeInteger(data.saved) || data.saved < 0) {
        throw new Error('The server returned an incomplete save confirmation. Your edits remain on this page.');
      }
      dirty.clear();
      deliberateNavigation = true;
      if (target) { target.searchParams.set('saved', '1'); window.location.assign(target); return; }
      const savedURL = new URL(window.location.href);
      savedURL.searchParams.set('saved', '1');
      window.location.assign(savedURL);
    } catch(error) {
      status.textContent = error.message;
      controls.forEach(control => { control.disabled = false; });
    } finally { saving = false; form.removeAttribute('aria-busy'); }
  }
  form.addEventListener('submit', event => { event.preventDefault(); savePending(); });
  tabs.forEach(link => link.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
    event.preventDefault(); savePending(destination(link));
  }));
  document.querySelector('.gw-filters')?.addEventListener('submit', event => {
    event.preventDefault();
    const filters = event.currentTarget;
    const target = new URL(filters.action, window.location.href);
    new FormData(filters).forEach((value, key) => target.searchParams.set(key, value));
    target.searchParams.set('load', '1');
    savePending(target);
  });
  document.querySelectorAll('[data-grade-search]').forEach(search => search.addEventListener('submit', event => {
    event.preventDefault();
    const target = new URL(search.getAttribute('action') || window.location.pathname, window.location.href);
    new FormData(search).forEach((value, key) => target.searchParams.set(key, value));
    target.searchParams.set('component', activeComponent);
    if (selectedRow) target.searchParams.set('student', selectedRow.dataset.gradeStudentRow);
    savePending(target);
  }));
  document.querySelectorAll('.gw a[data-grade-navigation]').forEach(link => link.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0 || link.target === '_blank') return;
    event.preventDefault();
    savePending(new URL(link.href, window.location.href));
  }));
})();
