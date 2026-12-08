(() => {
    'use strict';
    const form = document.querySelector('form[data-subject-options]');
    if (!form) return;
    const section = form.querySelector('#id_section');
    const teacher = form.querySelector('#id_teacher');
    const subject = form.querySelector('#id_subject');
    if (!section || !subject) return;
    const status = document.createElement('p');
    status.className = 'subject-options-status';
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    subject.insertAdjacentElement('afterend', status);
    let controller, generation = 0, loading = false;
    async function refresh() {
        if (controller) controller.abort();
        const current = ++generation;
        const previous = subject.value;
        subject.replaceChildren(new Option(section.value ? 'Loading subjects…' : 'Choose a section first', ''));
        subject.disabled = true;
        status.textContent = '';
        loading = false;
        if (!section.value) return;
        loading = true;
        controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 10000);
        try {
            const url = new URL(form.dataset.subjectOptions, location.origin);
            url.searchParams.set('section', section.value);
            if (form.dataset.assignment) url.searchParams.set('assignment', form.dataset.assignment);
            if (teacher?.value) url.searchParams.set('teacher', teacher.value);
            const response = await fetch(url, {credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: controller.signal});
            if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw Error('Unavailable');
            const data = await response.json();
            if (current !== generation) return;
            subject.replaceChildren(new Option(data.subjects.length ? 'Choose a subject' : 'No applicable subjects', ''));
            data.subjects.forEach(item => subject.add(new Option(item.label, item.id)));
            if (data.subjects.some(item => String(item.id) === previous)) subject.value = previous;
            subject.disabled = !data.subjects.length;
            if (!data.subjects.length) status.textContent = 'Set the subject’s Grade Levels in Subjects first.';
        } catch (_) {
            if (current !== generation) return;
            subject.replaceChildren(new Option('Subjects unavailable', ''));
            status.textContent = 'Could not load subjects. Check your connection and reload the form.';
        } finally {
            clearTimeout(timeout);
            if (current === generation) loading = false;
        }
    }
    section.addEventListener('change', refresh);
    teacher?.addEventListener('change', refresh);
    form.addEventListener('submit', event => {
        if (loading) { event.preventDefault(); status.textContent = 'Wait for the subject list to finish loading.'; }
    });
    // Server renders existing and invalid submissions. Preserve their selection.
    if (!section.value) { subject.disabled = true; subject.replaceChildren(new Option('Choose a section first', '')); }
    else if (subject.options.length <= 1) void refresh();
})();
