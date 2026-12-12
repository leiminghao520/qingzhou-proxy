import { bytes } from './chart.js';

const $ = (selector) => document.querySelector(selector);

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

function updateDashboard(data) {
  const m = data.metrics;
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

export function setupPolling(canvas, chart) {
  const status = $('#chart-status');
  const links = document.querySelectorAll('.segmented a[data-period]');
  const periodInput = $('input[name="period"]');
  let latest = 0;
  let timer;
  let switching = false;
  let expired = false;

  function schedule() {
    clearTimeout(timer);
    if (!expired && !document.hidden) timer = setTimeout(() => refresh(), 30000);
  }

  function selectPeriod(link) {
    const period = link.dataset.period;
    canvas.dataset.period = period;
    if (periodInput) periodInput.value = period;
    links.forEach((item) => {
      item.classList.toggle('selected', item === link);
      if (item === link) item.setAttribute('aria-current', 'true');
      else item.removeAttribute('aria-current');
    });
    history.replaceState(null, '', link.href);
  }

  async function refresh(link = null) {
    if (expired || (!link && (switching || document.hidden))) return;
    if (!link && $('#confirm-dialog')?.open) {
      schedule();
      return;
    }
    // 切换周期优先于轮询，只有最新请求能更新页面、报错或安排下次刷新。
    clearTimeout(timer);
    const id = ++latest;
    switching = Boolean(link);
    const period = link?.dataset.period || canvas.dataset.period;
    const query = new URLSearchParams(canvas.dataset.scopeQuery);
    query.set('period', period);
    if (link) status.textContent = '正在切换统计周期…';
    try {
      const response = await fetch('/api/overview?' + query, {
        headers: { Accept: 'application/json' }, cache: 'no-store',
      });
      if (id !== latest) return;
      if (response.status === 401) {
        expired = true;
        status.textContent = '登录已过期，请重新登录。';
        const login = document.createElement('a');
        login.href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
        login.textContent = ' 前往登录 →';
        status.append(login);
        return;
      }
      if (!response.ok) throw new Error('统计请求失败');
      const data = await response.json();
      if (id !== latest) return;
      if (data.metrics.period !== period) throw new Error('统计周期不匹配');
      chart.update(data.metrics);
      if (canvas.dataset.liveDashboard === 'true') updateDashboard(data);
      if (link) selectPeriod(link);
      status.textContent = data.metrics.fresh ? '统计正常更新' : '统计尚未就绪或已过期';
    } catch {
      if (id !== latest) return;
      if (link) location.href = link.href;
      else status.textContent = '暂时无法刷新，显示的是上次数据。稍后自动重试。';
    } finally {
      if (id === latest) {
        switching = false;
        schedule();
      }
    }
  }

  links.forEach((link) => {
    link.addEventListener('click', (event) => {
      if (expired || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      return refresh(link);
    });
  });
  document.addEventListener('visibilitychange', () => {
    clearTimeout(timer);
    if (!document.hidden) refresh();
  });
  schedule();
}
