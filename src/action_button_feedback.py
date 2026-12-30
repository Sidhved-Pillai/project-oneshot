"""Immediate loading feedback for Streamlit action buttons."""


def action_button_feedback_script():
    return """<script>
(() => {
  const host = window.parent;
  const doc = host.document;
  const app = doc.querySelector('[data-testid="stApp"]');
  if (!app) return;

  host.__oneshotButtonFeedback?.abort();
  const guard = new host.AbortController();
  host.__oneshotButtonFeedback = guard;
  const selector = '[data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button, [data-testid="stDownloadButton"] button';
  const stateAttribute = 'data-test-script-state';
  const minimumFeedback = 160;
  let pending = null;
  let timer;

  const style = doc.createElement('style');
  style.textContent = `
    button[data-oneshot-loading] {
      filter: grayscale(.85) brightness(.92) !important;
      opacity: .75 !important;
      cursor: progress !important;
    }
  `;
  doc.head.append(style);

  function clear() {
    host.clearTimeout(timer);
    if (!pending) return;
    const { button, priorBusy } = pending;
    button.removeAttribute('data-oneshot-loading');
    if (priorBusy === null) button.removeAttribute('aria-busy');
    else button.setAttribute('aria-busy', priorBusy);
    pending = null;
  }

  function running() {
    return ['running', 'rerunRequested', 'stopRequested'].includes(app.getAttribute(stateAttribute));
  }

  function sync() {
    if (!pending) return;
    if (running()) {
      pending.observedRun = true;
      host.clearTimeout(timer);
    } else if (pending.observedRun) {
      host.clearTimeout(timer);
      timer = host.setTimeout(clear, Math.max(0, pending.minimumUntil - Date.now()));
    }
  }

  doc.addEventListener('click', event => {
    if (!event.isTrusted) return;
    const button = event.target.closest?.(selector);
    if (!button || button.disabled || button.getAttribute('aria-disabled') === 'true') return;
    clear();
    pending = { button, priorBusy: button.getAttribute('aria-busy'),
                minimumUntil: Date.now() + minimumFeedback, observedRun: false };
    button.setAttribute('data-oneshot-loading', '');
    button.setAttribute('aria-busy', 'true');
    // Actions such as downloads may complete entirely in the browser.
    timer = host.setTimeout(clear, 650);
    sync();
  }, {capture: true, signal: guard.signal});

  const observer = new host.MutationObserver(sync);
  observer.observe(app, {attributes: true, attributeFilter: [stateAttribute]});
  guard.signal.addEventListener('abort', () => {
    observer.disconnect();
    clear();
    style.remove();
  }, {once: true});
})();
</script>"""
