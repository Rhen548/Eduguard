/* Presentation-only navigation accessibility. Existing toggles and handlers stay in place. */
(() => {
  'use strict';
  const shell = document.getElementById('shell');
  const sidebar = document.getElementById('sidebar');
  const toggle = document.getElementById('menuToggle');
  if (!shell || !sidebar || !toggle) return;
  const mobile = window.matchMedia('(max-width: 1000px)');
  let wasOpen = false;
  function sync() {
    const open = mobile.matches && shell.classList.contains('sidebar-open');
    toggle.setAttribute('aria-expanded', String(open));
    sidebar.inert = mobile.matches && !open;
    if (open && !wasOpen) {
      sidebar.querySelector('.nav-link.active, .nav-link')?.focus({preventScroll: true});
    } else if (wasOpen && !open && mobile.matches && sidebar.contains(document.activeElement)) {
      toggle.focus({preventScroll: true});
    }
    wasOpen = open;
  }
  new MutationObserver(sync).observe(shell, {attributes: true, attributeFilter: ['class']});
  mobile.addEventListener('change', () => { shell.classList.remove('sidebar-open'); sync(); });
  document.addEventListener('keydown', event => {
    if (!mobile.matches || !shell.classList.contains('sidebar-open')) return;
    if (event.key === 'Escape') {
      shell.classList.remove('sidebar-open');
      toggle.focus();
    } else if (event.key === 'Tab') {
      const items = [toggle, ...sidebar.querySelectorAll('a[href], button:not([disabled])')]
        .filter(item => item.getClientRects().length && !item.closest('[inert]'));
      if (items.length) {
        const index = items.indexOf(document.activeElement);
        const next = index < 0 ? 0 : (index + (event.shiftKey ? -1 : 1) + items.length) % items.length;
        event.preventDefault();
        items[next].focus();
      }
    }
  });
  sync();
  const setupNav = document.querySelector('.admin-setup-nav');
  const activeCategory = setupNav?.querySelector('[aria-current="page"]');
  if (setupNav && activeCategory && setupNav.scrollWidth > setupNav.clientWidth) {
    setupNav.scrollLeft = activeCategory.offsetLeft - setupNav.offsetLeft - 12;
  }
})();
