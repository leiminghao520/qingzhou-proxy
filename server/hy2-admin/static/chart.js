const $ = (selector) => document.querySelector(selector);

export const bytes = (value) => {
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

export function setupChart(canvas) {
  // 流量趋势图与悬停 Tooltip
  const root = document.documentElement;
  const tooltip = $('#chart-tooltip');
  let points = canvas ? JSON.parse(canvas.dataset.points || '[]') : [];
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

  function update(metrics) {
    points = metrics.points || [];
    hoverIndex = null;
    if (tooltip) tooltip.hidden = true;
    drawChart();
    refreshRows();
    $('#chart-quality').textContent = metrics.complete ? '数据连续' : '所选时段数据不完整；缺失区间未计入用量。';
  }
  return { drawChart, update };
}
