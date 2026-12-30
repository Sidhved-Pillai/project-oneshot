"""Restore the active top-level tab after Streamlit rebuilds the tab list."""

import json


def tab_persistence_script(user=''):
    storage_key = json.dumps(f'oneshot_tab:{user}').replace('<', '\\u003c')
    return '''<script>
(() => {
  const host = window.parent, doc = host.document;
  const storageKey = ''' + storage_key + ''';
  const listSelector = '[data-testid="stTabs"] [data-baseweb="tab-list"]';
  const tabSelector = '[data-testid="stTab"]';
  host.__oneshotTabPersistence?.abort();
  const guard = new host.AbortController();
  host.__oneshotTabPersistence = guard;

  let remembered = new host.URL(host.location.href).searchParams.get('oneshot_tab');
  try { remembered = host.sessionStorage.getItem(storageKey) || remembered; } catch (_) {}
  let frame = null;
  let keyboardPending = false;

  function syncUrl() {
    if (!remembered) return;
    const url = new host.URL(host.location.href);
    if (url.searchParams.get('oneshot_tab') === remembered) return;
    url.searchParams.set('oneshot_tab', remembered);
    host.history.replaceState(host.history.state, '', url);
  }

  function remember(tab) {
    const list = doc.querySelector(listSelector);
    if (!tab || !list?.contains(tab)) return;
    const name = tab.textContent.trim();
    if (!name) return;
    remembered = name;
    try { host.sessionStorage.setItem(storageKey, name); } catch (_) {}
    syncUrl();
  }

  function restore() {
    frame = null;
    if (keyboardPending || guard.signal.aborted || !remembered) return;
    const list = doc.querySelector(listSelector);
    const wanted = Array.from(list?.querySelectorAll(tabSelector) || [])
      .find(tab => tab.textContent.trim() === remembered && tab.getClientRects().length);
    if (!wanted) return;
    if (wanted.getAttribute('aria-selected') !== 'true') {
      wanted.click();
    } else {
      const opener = remembered === 'Generate Reports' ? '.st-key-report_studio_open button' :
        ['Ledger', 'Pending Payments'].includes(remembered) ? '.st-key-ledger_open button' : null;
      const open = opener && doc.querySelector(opener);
      if (open && !open.dataset.openRequested) {
        open.dataset.openRequested = 'true';
        open.click();
      } else if (remembered === 'Generate Reports' && !open && host.__oneshotRemarksDirty) {
        const refresh = doc.querySelector('.st-key-trip_note_report_refresh button');
        if (refresh) {
          host.__oneshotRemarksDirty = false;
          refresh.click();
        }
      }
    }
    syncUrl();
    if (remembered !== 'Direct Expenses' && wanted.getAttribute('aria-selected') === 'true') {
      const dirty = doc.querySelector('[data-oneshot-expense-snapshot-dirty]');
      const refresh = doc.querySelector('.st-key-refresh_expense_snapshot button');
      if (dirty && refresh && !dirty.dataset.refreshRequested) {
        dirty.dataset.refreshRequested = 'true';
        refresh.click();
      }
    }
  }

  function scheduleRestore() {
    if (frame === null && !guard.signal.aborted) frame = host.requestAnimationFrame(restore);
  }

  doc.addEventListener('click', event => {
    remember(event.target.closest?.(tabSelector));
  }, {capture:true, signal:guard.signal});
  doc.addEventListener('keydown', event => {
    const tab = event.target.closest?.(tabSelector);
    if (!tab || !doc.querySelector(listSelector)?.contains(tab)) return;
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    keyboardPending = true;
    host.requestAnimationFrame(() => {
      if (guard.signal.aborted) return;
      remember(doc.querySelector(listSelector)?.querySelector(tabSelector + '[aria-selected="true"]'));
      keyboardPending = false;
      scheduleRestore();
    });
  }, {capture:true, signal:guard.signal});

  const observer = new host.MutationObserver(scheduleRestore);
  observer.observe(doc.body, {subtree:true, childList:true, attributes:true, attributeFilter:['aria-selected']});
  guard.signal.addEventListener('abort', () => {
    observer.disconnect();
    if (frame !== null) host.cancelAnimationFrame(frame);
  }, {once:true});
  scheduleRestore();
})();
</script>'''
