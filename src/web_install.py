"""Serve Oneshot's installable entry on the existing Streamlit origin."""
from pathlib import Path

import streamlit.components.v1 as components


# Registration exposes the original HTML at /component/src.web_install.install/.
# Community Cloud serves this route under its /~/+/ backend prefix.
components.declare_component("install", path=Path(__file__).with_name("install_frontend"))


REDIRECT = """<script>
(() => {
  try {
    const page = window.top;
    if (page.location.origin !== 'https://project-oneshot.streamlit.app' ||
        page.location.pathname !== '/' ||
        page.document.documentElement.hasAttribute('data-oneshot-install')) return;

    const entry = new URL('/~/+/component/src.web_install.install/index.html', page.location.origin);
    entry.search = page.location.search;

    // Streamlit Cloud sandboxes the workspace. Run the navigation in the
    // same-origin hosting document so it can replace its own URL.
    const script = page.document.createElement('script');
    script.textContent = `window.location.replace(${JSON.stringify(entry.href)});`;
    page.document.head.appendChild(script);
    script.remove();
  } catch (_) {
    // Cross-origin embeds and restricted frames can continue to use the workspace.
  }
})();
</script>"""


def route_to_install_page():
    components.html(REDIRECT, height=0, scrolling=False)
