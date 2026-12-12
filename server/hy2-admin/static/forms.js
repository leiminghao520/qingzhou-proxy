const $ = (selector) => document.querySelector(selector);

export function setupForms() {
  const toast = (message) => {
    const el = $('#toast');
    if (!el) return;
    el.textContent = message;
    el.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { el.hidden = true; }, 3500);
  };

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

}
