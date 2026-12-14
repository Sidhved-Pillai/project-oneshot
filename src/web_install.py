"""Serve Oneshot's installable entry on the existing Streamlit origin."""
from pathlib import Path

import streamlit.components.v1 as components


# Registration exposes the original HTML at /component/src.web_install.install/.
# Community Cloud serves this route under its /~/+/ backend prefix.
components.declare_component("install", path=Path(__file__).with_name("install_frontend"))
