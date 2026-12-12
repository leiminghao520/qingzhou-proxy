(() => {
  'use strict';
  const root = document.documentElement;
  const $ = (selector) => document.querySelector(selector);

  const toast = (message) => {
    const el = $('#toast');
    if (!el) return;
    el.textContent = message;
    el.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { el.hidden = true; }, 3500);
  };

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

  // 订阅地址显隐与通用复制按钮
  $('#subscription-visibility')?.addEventListener('click', (event) => {
    const input = $('#subscription-url');
    const button = event.currentTarget;
    if (!input) return;
    const visible = input.type === 'password';
    input.type = visible ? 'text' : 'password';
    button.setAttribute('aria-pressed', String(visible));
    button.textContent = visible ? '隐藏订阅地址' : '显示订阅地址';
  });

  document.querySelectorAll('[data-copy]').forEach((button) => {
    button.addEventListener('click', async () => {
      const input = document.getElementById(button.dataset.copy);
      if (!input) return;
      const label = button.dataset.copyLabel || '地址';
      try {
        await navigator.clipboard.writeText(input.value);
        toast(label + '已复制');
      } catch {
        input.focus();
        input.select();
        toast('已选中' + label + '，请按复制快捷键或长按复制');
      }
    });
  });

  // 倒计时只提示有效期；是否已兑换始终由服务端核验，不在页面假定配对成功。
  const pairingExpiry = $('#pairing-expiry');
  if (pairingExpiry) {
    const deadline = Number(pairingExpiry.dataset.expires) * 1000;
    if (Number.isFinite(deadline)) {
      const update = () => {
        const seconds = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
        pairingExpiry.textContent = seconds > 0
          ? '剩余 ' + String(Math.floor(seconds / 60)).padStart(2, '0') + ':' + String(seconds % 60).padStart(2, '0')
          : '配对码已过期';
        if (seconds === 0) {
          const copyBtn = $('#pairing-copy');
          if (copyBtn) copyBtn.disabled = true;
          pairingExpiry.classList.add('expired');
          clearInterval(pairingTimer);
        }
      };
      const pairingTimer = setInterval(update, 1000);
      update();
    }
  }

  document.querySelectorAll('.qr-details').forEach((details) => {
    details.addEventListener('toggle', () => {
      const img = details.querySelector('img[data-src]');
      if (details.open && img) {
        img.src = img.dataset.src;
        delete img.dataset.src;
      }
    });
  });

  // 筛选器下拉切换自动提交
  document.querySelectorAll('select[data-auto-submit]').forEach((select) => {
    select.addEventListener('change', () => {
      select.form?.requestSubmit();
    });
  });

  // 二次确认弹窗与提交防重（只禁用提交按钮，不误伤普通功能按钮）
  const dialog = $('#confirm-dialog');
  let pendingForm = null;
  $('#confirm-cancel')?.addEventListener('click', () => dialog?.close());
  $('#confirm-accept')?.addEventListener('click', () => {
    const form = pendingForm;
    dialog?.close();
    if (form) {
      form.dataset.confirmed = 'true';
      form.requestSubmit();
    }
  });
  dialog?.addEventListener('close', () => { pendingForm = null; });

  document.querySelectorAll('form[method="post"]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (form.dataset.confirm && !form.dataset.confirmed) {
        event.preventDefault();
        pendingForm = form;
        const msg = $('#confirm-message');
        if (msg) msg.textContent = form.dataset.confirm;
        dialog?.showModal();
        $('#confirm-cancel')?.focus();
        return;
      }
      if (form.dataset.submitted) {
        event.preventDefault();
        return;
      }
      form.dataset.submitted = 'true';
      form.querySelectorAll('button[type="submit"], button:not([type])').forEach((button) => {
        button.disabled = true;
        button.textContent = '处理中…';
      });
    });
  });

  window.addEventListener('pageshow', (event) => {
    if (event.persisted) location.reload();
  });

  // 工具函数
  const bytes = (value) => {
    if (value === null || value === undefined) return '—';
    const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
    let v = Number(value);
    let i = 0;
    while (v >= 1024 && i < 4) {
      v /= 1024;
      i++;
    }
    return v.toFixed(1) + ' ' + units[i];
  };

  const bj = (value) => {
    if (!value) return '尚无记录';
    const iso = value.includes('T') ? value : value.replace(' ', 'T') + 'Z';
    return new Intl.DateTimeFormat('zh-CN', {
      timeZone: 'Asia/Shanghai',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).format(new Date(iso));
  };

  // 流量趋势图与悬停 Tooltip
  const canvas = $('#traffic-chart');
  const tooltip = $('#chart-tooltip');
  let points = canvas ? JSON.parse(canvas.dataset.points || '[]') : [];
  let activePeriod = canvas?.dataset.period || new URLSearchParams(location.search).get('period') || '24h';
  let hoverIndex = null;

  function chartBounds() {
    if (!canvas) return null;
    const box = canvas.parentElement;
    const w = box.clientWidth;
    const h = box.clientHeight;
    if (!w || !h) return null;
    const left = 62;
    const right = 14;
    const top = 14;
    const bottom = 30;
    return { w, h, left, right, top, bottom, cw: w - left - right, ch: h - top - bottom };
  }

  function drawChart() {
    if (!canvas) return;
    const b = chartBounds();
    if (!b) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = b.w * dpr;
    canvas.height = b.h * dpr;
    const ctx = canvas.getContext('2d');
    ctx.scale(dpr, dpr);

    const style = getComputedStyle(root);
    const muted = style.getPropertyValue('--muted').trim() || '#5a6d82';
    const lineColor = style.getPropertyValue('--line').trim() || '#dde5ee';
    const panelColor = style.getPropertyValue('--panel').trim() || '#ffffff';
    const rxColor = style.getPropertyValue('--chart-rx').trim() || '#0f766e';
    const txColor = style.getPropertyValue('--chart-tx').trim() || '#4f79c6';

    const emptyEl = $('#chart-empty');
    const valid = points.some((p) => p.rx !== null || p.tx !== null);
    if (emptyEl) emptyEl.hidden = valid;

    const max = Math.max(1024, ...points.flatMap((p) => [p.rx || 0, p.tx || 0])) * 1.15;
    const xAt = (i) => b.left + i * b.cw / Math.max(1, points.length - 1);
    const yAt = (val) => b.top + b.ch * (1 - val / max);

    ctx.font = '11px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    ctx.textBaseline = 'middle';
    for (let i = 0; i <= 4; i++) {
      const y = b.top + b.ch * i / 4;
      ctx.strokeStyle = lineColor;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(b.left, y);
      ctx.lineTo(b.w - b.right, y);
      ctx.stroke();
      ctx.fillStyle = muted;
      ctx.textAlign = 'right';
      ctx.fillText(bytes(max * (1 - i / 4)), b.left - 8, y);
    }

    ctx.textAlign = 'center';
    const step = Math.max(1, Math.ceil(points.length / (b.w < 450 ? 4 : 7)));
    let lastLabelX = -Infinity;
    for (let i = 0; i < points.length; i++) {
      if (i % step !== 0 && i !== points.length - 1) continue;
      const lx = xAt(i);
      if (lx - lastLabelX < 46) continue;
      const label = points[i].label || '';
      ctx.fillStyle = muted;
      ctx.fillText(label.length > 10 ? label.slice(11) : label.slice(5), lx, b.h - 10);
      lastLabelX = lx;
    }

    // 悬停准星线
    if (hoverIndex !== null && points[hoverIndex]) {
      const hx = xAt(hoverIndex);
      ctx.strokeStyle = muted;
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(hx, b.top);
      ctx.lineTo(hx, b.top + b.ch);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    for (const [key, color, fillAlpha] of [['tx', txColor, 0.08], ['rx', rxColor, 0.14]]) {
      // 分段绘制折线与浅色面积填充，不跨过缺失区间
      let seg = [];
      const flushSeg = () => {
        if (!seg.length) return;
        if (seg.length > 1) {
          ctx.save();
          ctx.beginPath();
          ctx.moveTo(seg[0].x, b.top + b.ch);
          seg.forEach((pt) => ctx.lineTo(pt.x, pt.y));
          ctx.lineTo(seg[seg.length - 1].x, b.top + b.ch);
          ctx.closePath();
          ctx.globalAlpha = fillAlpha;
          ctx.fillStyle = color;
          ctx.fill();
          ctx.restore();
        }
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        seg.forEach((pt, idx) => (idx === 0 ? ctx.moveTo(pt.x, pt.y) : ctx.lineTo(pt.x, pt.y)));
        ctx.stroke();
        seg = [];
      };

      points.forEach((point, i) => {
        if (point[key] === null || point[key] === undefined) {
          flushSeg();
          return;
        }
        seg.push({ x: xAt(i), y: yAt(point[key]) });
      });
      flushSeg();

      points.forEach((point, i) => {
        if (point[key] === null || point[key] === undefined) return;
        const px = xAt(i);
        const py = yAt(point[key]);
        const isHover = hoverIndex === i;
        ctx.beginPath();
        ctx.arc(px, py, isHover ? 4.5 : 2.2, 0, Math.PI * 2);
        ctx.fillStyle = isHover ? panelColor : color;
        ctx.fill();
        if (isHover) {
          ctx.lineWidth = 2;
          ctx.strokeStyle = color;
          ctx.stroke();
        }
      });
    }
  }

  function updateTooltip(clientX) {
    if (!canvas || !tooltip || !points.length) return;
    const b = chartBounds();
    if (!b) return;
    const rect = canvas.getBoundingClientRect();
    const relX = clientX - rect.left;
    const ratio = Math.min(1, Math.max(0, (relX - b.left) / Math.max(1, b.cw)));
    const idx = Math.round(ratio * (points.length - 1));
    if (!points[idx]) return;
    hoverIndex = idx;
    const pt = points[idx];
    const xPos = b.left + idx * b.cw / Math.max(1, points.length - 1);

    tooltip.replaceChildren();
    const title = document.createElement('strong');
    title.textContent = pt.label || '—';
    const rowRx = document.createElement('div');
    rowRx.className = 'chart-tooltip-row';
    rowRx.innerHTML = '<span>下载</span><span></span>';
    rowRx.lastElementChild.textContent = bytes(pt.rx);
    const rowTx = document.createElement('div');
    rowTx.className = 'chart-tooltip-row';
    rowTx.innerHTML = '<span>上传</span><span></span>';
    rowTx.lastElementChild.textContent = bytes(pt.tx);
    const rowState = document.createElement('div');
    rowState.className = 'chart-tooltip-row';
    rowState.innerHTML = '<span>采样</span><span></span>';
    rowState.lastElementChild.textContent = pt.complete ? '完整' : (pt.rx === null && pt.tx === null ? '无数据' : '不完整');
    tooltip.append(title, rowRx, rowTx, rowState);
    tooltip.hidden = false;

    const tipW = tooltip.offsetWidth || 170;
    const clampedLeft = Math.min(Math.max(8, xPos + 12 > b.w - tipW ? xPos - tipW - 12 : xPos + 12), Math.max(8, b.w - tipW - 8));
    tooltip.style.left = clampedLeft + 'px';
    drawChart();
  }

  function hideTooltip() {
    if (hoverIndex !== null) {
      hoverIndex = null;
      drawChart();
    }
    if (tooltip) tooltip.hidden = true;
  }

  if (canvas) {
    new ResizeObserver(drawChart).observe(canvas.parentElement);
    drawChart();
    canvas.addEventListener('mousemove', (e) => updateTooltip(e.clientX));
    canvas.addEventListener('mouseleave', hideTooltip);
    canvas.addEventListener('touchstart', (e) => {
      if (e.touches[0]) updateTooltip(e.touches[0].clientX);
    }, { passive: true });
    canvas.addEventListener('touchmove', (e) => {
      if (e.touches[0]) updateTooltip(e.touches[0].clientX);
    }, { passive: true });
    canvas.addEventListener('touchend', hideTooltip);
  }

  function refreshRows() {
    const body = $('#chart-rows');
    if (!body) return;
    body.replaceChildren(...points.map((point) => {
      const tr = document.createElement('tr');
      for (const value of [point.label, bytes(point.tx), bytes(point.rx), point.complete ? '完整' : '不完整']) {
        const td = document.createElement('td');
        td.textContent = value;
        tr.append(td);
      }
      return tr;
    }));
  }

  function updateServiceCards(service) {
    const cards = $('#service-cards');
    if (!cards || !service) return;
    cards.querySelectorAll('[data-service-key]').forEach((card) => {
      const key = card.dataset.serviceKey;
      const badge = card.querySelector('.badge');
      if (!badge) return;
      const val = service[key];
      badge.textContent = val === 'active' ? '运行中' : (val ? '异常' : '未知');
      badge.className = 'badge ' + (val === 'active' ? 'positive' : 'warning');
    });
  }

  async function fetchOverview(period) {
    const scope = canvas?.dataset.scopeQuery || '';
    const query = 'period=' + encodeURIComponent(period) + (scope ? '&' + scope : '');
    const response = await fetch('/api/overview?' + query, {
      headers: { Accept: 'application/json' },
      cache: 'no-store',
    });
    if (response.status === 401) {
      clearTimeout(timer);
      const status = $('#live-status');
      if (status) {
        status.textContent = '登录已过期，请重新登录。';
        const a = document.createElement('a');
        a.href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
        a.textContent = ' 前往登录 →';
        status.append(a);
      }
      return null;
    }
    if (!response.ok) throw new Error('overview fetch failed');
    return response.json();
  }

  function applyOverview(data, updateCards) {
    const m = data.metrics;
    points = m.points || [];
    hoverIndex = null;
    drawChart();
    refreshRows();
    const qEl = $('#chart-quality');
    if (qEl) {
      qEl.textContent = m.complete ? '数据连续' : '所选时段数据不完整；缺失区间未计入用量。';
    }
    if (!updateCards) return;

    const rxEl = $('#metric-rx');
    const txEl = $('#metric-tx');
    const onEl = $('#metric-online');
    if (rxEl) rxEl.textContent = bytes(m.rx);
    if (txEl) txEl.textContent = bytes(m.tx);
    if (onEl) onEl.textContent = m.online ?? '—';

    const status = $('#live-status');
    if (status) {
      status.className = 'notice ' + (m.fresh ? 'info' : 'warning');
      status.replaceChildren(document.createTextNode(m.fresh ? '统计正常更新' : '统计尚未就绪或已过期，当前在线状态未知'));
      const span = document.createElement('span');
      span.textContent = '最近有效采集：' + bj(m.captured_at);
      status.append(span);
    }
    updateServiceCards(data.service);
  }

  // 无刷新切换统计周期（支持首页、用户页与设备页）
  document.querySelectorAll('.segmented a[data-period]').forEach((link) => {
    link.addEventListener('click', async (event) => {
      if (!canvas || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      const targetPeriod = link.dataset.period;
      if (!targetPeriod) return;
      try {
        const data = await fetchOverview(targetPeriod);
        if (!data) return;
        activePeriod = targetPeriod;
        document.querySelectorAll('.segmented a[data-period]').forEach((item) => {
          const matched = item.dataset.period === targetPeriod;
          item.classList.toggle('selected', matched);
          if (matched) item.setAttribute('aria-current', 'true');
          else item.removeAttribute('aria-current');
        });
        applyOverview(data, canvas.dataset.liveDashboard === 'true');
        history.replaceState(null, '', link.href);
      } catch {
        location.href = link.href;
      }
    });
  });

  let timer;
  async function refresh() {
    if (!canvas || document.hidden || dialog?.open) {
      schedule();
      return;
    }
    try {
      const data = await fetchOverview(activePeriod);
      if (!data) return;
      applyOverview(data, canvas.dataset.liveDashboard === 'true');
    } catch {
      const status = $('#live-status');
      if (status && canvas.dataset.liveDashboard === 'true') {
        status.className = 'notice warning';
        status.textContent = '暂时无法刷新，显示的是上次数据。稍后自动重试。';
      }
    }
    schedule();
  }

  function schedule() {
    clearTimeout(timer);
    if (canvas && !document.hidden) timer = setTimeout(refresh, 30000);
  }

  document.addEventListener('visibilitychange', () => {
    clearTimeout(timer);
    if (!document.hidden && canvas) refresh();
  });

  schedule();
})();
