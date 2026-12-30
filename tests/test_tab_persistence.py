import shutil
import subprocess

import pytest

from src.tab_persistence import tab_persistence_script


def test_top_level_tab_survives_streamlit_url_updates_and_remounts():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is needed for browser event simulation')
    script = tab_persistence_script('Sid').removeprefix('<script>').removesuffix('</script>')
    harness = '''
const assert = require('node:assert/strict');
let list, selected, observe, dirty, refreshes=0, frameId=0, reportOpens=0, ledgerOpens=0;
const frames = new Map(), storage = new Map(), listeners = {};
const refresh = {click(){refreshes++}};
const reportOpener = {dataset:{},click(){reportOpens++}};
const ledgerOpener = {dataset:{},click(){ledgerOpens++}};
const doc = {body:{}, querySelector(selector){
    if (selector.includes('tab-list')) return list;
    if (selector === '[data-oneshot-expense-snapshot-dirty]') return dirty;
    if (selector === '.st-key-refresh_expense_snapshot button') return refresh;
    if (selector === '.st-key-report_studio_open button') return reportOpener;
    if (selector === '.st-key-ledger_open button') return ledgerOpener;
    return null;
  },
  addEventListener(name, handler){listeners[name]=handler}};
const host = {document:doc,AbortController,URL,
  location:{href:'https://example.com/?member_session=token'},
  history:{state:null,replaceState(_state,_title,url){host.location.href=String(url)}},
  sessionStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value)},
  requestAnimationFrame(callback){frames.set(++frameId,callback);return frameId},
  cancelAnimationFrame:id=>frames.delete(id),
  MutationObserver: class {
    constructor(callback){observe=callback}
    observe(){}
    disconnect(){}
  }
};
global.window={parent:host};
function frame(){
  for(const [id, callback] of Array.from(frames)){frames.delete(id);callback()}
}
function mount(){
  const tabs = ['Dashboard','Records','Ledger','Generate Reports','Direct Expenses'].map(name=>({
    textContent:name,
    getAttribute:()=>String(selected===name),
    getClientRects:()=>[{}],
    click(){
      listeners.click({target:{closest:()=>this}});
      selected=name;
      observe();
    }
  }));
  list={contains:tab=>tabs.includes(tab),querySelectorAll:()=>tabs,
    querySelector:()=>tabs.find(tab=>tab.textContent===selected)};
  selected='Dashboard';
  return tabs;
}
const tabs = mount();
'''
    checks = '''
frame();
tabs[1].click();
frame();
assert.equal(new URL(host.location.href).searchParams.get('oneshot_tab'),'Records');

host.location.href='https://example.com/?member_session=token&record_filter=updated';
mount();
observe();
frame();
assert.equal(selected,'Records');
assert.equal(new URL(host.location.href).searchParams.get('record_filter'),'updated');
assert.equal(new URL(host.location.href).searchParams.get('member_session'),'token');

list.querySelectorAll()[2].click();
frame();
selected='Dashboard';
observe();
frame();
assert.equal(selected,'Ledger');
assert.equal(ledgerOpens,1);

listeners.keydown({target:{closest:()=>list.querySelector()},key:'ArrowRight'});
selected='Generate Reports';
observe();
frame();
assert.equal(selected,'Generate Reports');
assert.equal(storage.get('oneshot_tab:Sid'),'Generate Reports');
frame();
assert.equal(reportOpens,1);
list.querySelectorAll()[4].click();
frame();
dirty = {dataset:{}};
observe();
frame();
assert.equal(refreshes,0);
list.querySelectorAll()[3].click();
frame();
assert.equal(refreshes,1);
assert.equal(reportOpens,1);
observe();
frame();
assert.equal(refreshes,1);

'''
    reload_checks = '''
frame();
assert.equal(selected,'Generate Reports');
assert.equal(new URL(host.location.href).searchParams.get('oneshot_tab'),'Generate Reports');
'''
    subprocess.run([node, '-e', harness + script + checks
                    + "host.location.href='https://example.com/';mount();" + script + reload_checks],
                   check=True)
