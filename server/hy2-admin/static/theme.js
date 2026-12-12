(() => {
  'use strict';
  // 在样式表加载前同步写入主题属性，避免深色模式下首屏闪白。
  const root = document.documentElement;
  try {
    const saved = localStorage.getItem('hy2-theme');
    const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    const theme = saved === 'dark' || saved === 'light' ? saved : (prefersDark ? 'dark' : 'light');
    root.dataset.theme = theme;
  } catch {
    root.dataset.theme = 'light';
  }
})();
