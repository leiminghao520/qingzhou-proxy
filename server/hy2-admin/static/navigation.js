const $ = (selector) => document.querySelector(selector);

export function setupNavigation(drawChart) {
  const root = document.documentElement;
  // 主题切换按钮同步文案并重绘图表
  const syncThemeButton = () => {
    const btn = $('#theme-toggle');
    if (!btn) return;
    const isDark = root.dataset.theme === 'dark';
    btn.setAttribute('aria-label', isDark ? '切换浅色模式' : '切换深色模式');
    btn.textContent = isDark ? '☀' : '◐';
  };
  syncThemeButton();

  $('#theme-toggle')?.addEventListener('click', () => {
    root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('hy2-theme', root.dataset.theme); } catch {}
    syncThemeButton();
    drawChart();
  });

  // 移动端抽屉导航及无障碍焦点管理
  const sidebar = $('#sidebar');
  const menuToggle = $('#menu-toggle');
  const backdrop = $('#sidebar-backdrop');
  const mobileViewport = window.matchMedia('(max-width: 800px)');

  function syncMenuAvailability() {
    if (!sidebar) return;
    const mobile = mobileViewport.matches;
    if (!mobile) {
      document.body.classList.remove('menu-open');
      sidebar.inert = false;
      sidebar.setAttribute('aria-hidden', 'false');
      menuToggle?.setAttribute('aria-expanded', 'false');
      menuToggle?.setAttribute('aria-label', '展开导航');
      if (backdrop) backdrop.hidden = true;
    } else if (!document.body.classList.contains('menu-open')) {
      sidebar.inert = true;
      sidebar.setAttribute('aria-hidden', 'true');
      menuToggle?.setAttribute('aria-expanded', 'false');
      menuToggle?.setAttribute('aria-label', '展开导航');
      if (backdrop) backdrop.hidden = true;
    }
  }

  function openMenu() {
    if (!sidebar || !mobileViewport.matches) return;
    document.body.classList.add('menu-open');
    sidebar.inert = false;
    sidebar.setAttribute('aria-hidden', 'false');
    menuToggle?.setAttribute('aria-expanded', 'true');
    menuToggle?.setAttribute('aria-label', '收起导航');
    if (backdrop) backdrop.hidden = false;
    sidebar.querySelector('a')?.focus();
  }

  function closeMenu(returnFocus = false) {
    if (!sidebar) return;
    document.body.classList.remove('menu-open');
    sidebar.inert = mobileViewport.matches;
    sidebar.setAttribute('aria-hidden', String(mobileViewport.matches));
    menuToggle?.setAttribute('aria-expanded', 'false');
    menuToggle?.setAttribute('aria-label', '展开导航');
    if (backdrop) backdrop.hidden = true;
    if (returnFocus && mobileViewport.matches) menuToggle?.focus();
  }

  $('#menu-toggle')?.addEventListener('click', () => {
    if (document.body.classList.contains('menu-open')) closeMenu(true);
    else openMenu();
  });

  syncMenuAvailability();
  mobileViewport.addEventListener('change', syncMenuAvailability);
  backdrop?.addEventListener('click', () => closeMenu(true));

  document.addEventListener('keydown', (event) => {
    // 按 / 快速聚焦页面搜索框
    if (event.key === '/' && !event.metaKey && !event.ctrlKey && !event.altKey) {
      const activeTag = (document.activeElement?.tagName || '').toLowerCase();
      if (!['input', 'textarea', 'select'].includes(activeTag)) {
        const searchInput = $('input[type="search"]');
        if (searchInput) {
          event.preventDefault();
          searchInput.focus();
          searchInput.select();
          return;
        }
      }
    }
    if (!document.body.classList.contains('menu-open')) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      closeMenu(true);
      return;
    }
    if (event.key === 'Tab') {
      const items = [...sidebar.querySelectorAll('a[href],button:not([disabled]),[tabindex]:not([tabindex="-1"])')]
        .filter((item) => !item.hidden);
      if (!items.length) {
        event.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  document.addEventListener('focusin', (event) => {
    if (document.body.classList.contains('menu-open') && !sidebar.contains(event.target)) {
      sidebar.querySelector('a')?.focus();
    }
  });

}
