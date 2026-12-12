from html import escape
import json
import re

import streamlit as st
import streamlit.components.v1 as components
from sqlalchemy.exc import SQLAlchemyError

from .dialog_close import close_active_dialog
from .trip_notes_store import TRIP_NOTE_LIMIT


def trip_note_styles():
    st.markdown("""
    <style>
    .st-key-shyam_records_table [class*="st-key-trip_note_refresh_"] { display: none!important; }
    .st-key-shyam_records_table [class*="st-key-trip_note_add_"] button,
    .st-key-shyam_records_table [class*="st-key-trip_note_view_"] button {
        position: relative; overflow: visible; width: 32px; min-width: 32px;
        height: 30px; min-height: 30px; padding: 0; border-radius: 9px;
        border: 1px solid #e1d0ff; background: #fcf9ff; color: #7925ff; box-shadow: none;
    }
    .st-key-shyam_records_table [class*="st-key-trip_note_"] button p {
        position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%);
    }
    .st-key-shyam_records_table [class*="st-key-trip_note_"] button [data-testid="stIconMaterial"] {
        font-size: 19px;
    }
    .st-key-shyam_records_table [class*="st-key-trip_note_"] button:hover { border-color: #9455ff; }
    .st-key-shyam_records_table [class*="st-key-trip_note_view_"] button {
        background: #6535db; color: white; border-color: #6535db;
    }
    .st-key-shyam_records_table [class*="st-key-trip_note_view_"] button::after {
        content: ""; position: absolute; top: -4px; right: -4px; width: 9px; height: 9px;
        box-sizing: content-box; border: 1.5px solid white; border-radius: 50%; background: #9b43ff;
    }
    .st-key-shyam_records_table [class*="st-key-shyam_record_row_"]:has([class*="st-key-trip_note_view_"])
    [data-testid="stHorizontalBlock"] { background: #faf7ff!important; }

    [data-testid="stDialog"]:has(.st-key-trip_note_dialog) { background: #11163077; }
    [data-testid="stDialog"]:has(.st-key-trip_note_dialog) > div {
        align-items: center; padding-block: 16px; background: transparent;
    }
    [data-testid="stDialog"] [role="dialog"]:has(.st-key-trip_note_dialog) {
        position: relative; width: min(760px, calc(100vw - 24px)); min-width: 0;
        max-height: calc(100dvh - 32px); overflow: auto; box-sizing: border-box;
        border-radius: 22px; background: #f8f8ff; color: #101539;
        box-shadow: 0 18px 48px #10153942;
    }
    [role="dialog"]:has(.st-key-trip_note_dialog) > div:nth-child(2) {
        padding-inline: 30px!important;
    }
    [role="dialog"]:has(.st-key-trip_note_dialog) > div:first-child {
        position: absolute; width: 1px; height: 1px; padding: 0; margin: 0;
        overflow: hidden; clip-path: inset(50%);
    }
    [role="dialog"]:has(.st-key-trip_note_dialog) button[aria-label="Close"] {
        top: 20px; right: 24px; color: #101539;
    }
    .st-key-trip_note_dialog [data-testid="stVerticalBlock"] { gap: 12px; }
    .trip-note-header {
        display: flex; align-items: center; gap: 17px; padding: 0 38px 16px 0;
        border-bottom: 1px solid #e1e4f4;
    }
    .trip-note-heading {
        margin: 0; padding: 0; color: #101539; font-size: 25px; font-weight: 750; line-height: 1.2;
    }
    .trip-note-header:has(.saved) .trip-note-heading { font-size: 28px; }
    .trip-note-context, .trip-note-byline { margin-top: 5px; font-size: 14px; color: #384370; }
    .trip-note-badge {
        display: grid; place-items: center; flex: 0 0 52px; height: 52px;
        border-radius: 13px; color: #7925ff; background: #efe6ff; border: 1px solid #e1d0ff;
    }
    .trip-note-badge.saved { flex-basis: 64px; height: 64px; border-radius: 50%; background: #e8dcff; }
    .trip-note-symbol { font: 29px "Material Symbols Rounded"; font-feature-settings: "liga"; }
    .trip-note-byline .trip-note-symbol { font-size: 16px; vertical-align: text-bottom; }
    .st-key-trip_note_dialog [data-testid="stWidgetLabel"] p {
        color: #101539; font-size: 16px; font-weight: 700;
    }
    .st-key-trip_note_dialog [data-testid="stElementContainer"]:has(> [data-testid="stTextArea"]) {
        overflow: visible;
    }
    .st-key-trip_note_dialog [data-testid="stTextArea"] { position: relative; }
    .st-key-trip_note_dialog [data-testid="stTextAreaRootElement"] {
        border: 1px solid #749aff; border-radius: 13px; background: #f8f8ff; overflow: hidden;
    }
    .st-key-trip_note_dialog textarea {
        background: #f8f8ff!important; color: #101539!important; font-size: 16px; resize: none!important;
    }
    .st-key-trip_note_dialog textarea:focus { box-shadow: none!important; }
    .st-key-trip_note_dialog textarea::placeholder { color: #707a98; }
    .st-key-trip_note_dialog [data-testid="InputInstructions"] {
        display: block!important; position: absolute!important; top: 100%; right: 0; bottom: auto;
        text-align: right; font-size: 13px; color: #384370; padding-top: 4px;
    }
    .st-key-trip_note_dialog [data-testid="InputInstructions"] span:not(:last-child),
    .st-key-trip_note_dialog [data-testid="InputInstructions"] span::before { display: none; }
    .trip-note-count { text-align: right; font-size: 13px; color: #384370; margin-top: -8px; }
    .st-key-trip_note_dialog:has([data-testid="InputInstructions"]) .trip-note-count { visibility: hidden; }
    .st-key-trip_note_footer {
        border-top: 1px solid #e1e4f4; padding-top: 12px;
    }
    .st-key-trip_note_footer [data-testid="stHorizontalBlock"] {
        flex-wrap: wrap; justify-content: flex-end; gap: 12px;
    }
    .st-key-trip_note_footer [data-testid="stColumn"] { flex: 0 0 auto; width: auto; }
    .st-key-trip_note_footer button {
        min-height: 42px; border-radius: 11px; padding: 0 18px; white-space: nowrap;
    }
    .st-key-trip_note_footer button[kind="primary"] {
        color: white; background: linear-gradient(115deg, #6429f8, #6510f4);
        box-shadow: 0 4px 8px #6b24e933;
    }
    .st-key-trip_note_cancel button { color: #101539; border: 1px solid #dde0eb; background: #fff; }
    .st-key-trip_note_cancel button { min-width: 92px; }
    .st-key-trip_note_delete button { color: #d7192b; border: 1px solid #ffb4c0; background: #fff0f2; }
    .st-key-trip_note_dialog:has(.saved) .st-key-trip_note_footer button {
        min-height: 47px; font-size: 18px; padding-inline: 20px;
    }
    @media (max-width: 560px) {
        [role="dialog"]:has(.st-key-trip_note_dialog) > div:nth-child(2) {
            padding-inline: 16px!important;
        }
        .trip-note-header { gap: 10px; }
        .trip-note-badge, .trip-note-badge.saved { flex-basis: 42px; height: 42px; }
    }
    </style>
    """, unsafe_allow_html=True)


@st.fragment
def render_trip_note_control(store, user, request_number, context, has_note):
    has_note = st.session_state.get('_trip_note_changes', {}).get(request_number, has_note)
    st.button('Refresh note icon', key=f'trip_note_refresh_{request_number}')
    if _trip_note_button(request_number, has_note):
        st.session_state.pop(f'trip_note_text_{request_number}', None)
        _show_trip_note(store, user, request_number, context)


def _trip_note_button(request_number, has_note):
    action = 'view' if has_note else 'add'
    label = 'View Note' if has_note else 'Add Notes'
    return st.button(
        label, icon=':material/chat:' if has_note else ':material/speaker_notes:',
        key=f'trip_note_{action}_{request_number}', help=label,
    )


def _trip_note_editor(store, user, request_number, context, saved_note):
    if st.session_state.get('authenticated_user') != user or user != 'Shyam':
        return
    title = 'Trip Note' if saved_note else 'Trip Notes'
    with st.container(key='trip_note_dialog'):
        st.html(f"""
        <div class="trip-note-header">
            <span class="trip-note-badge{' saved' if saved_note else ''}" aria-hidden="true">
                <span class="trip-note-symbol">chat</span>
            </span>
            <div><h2 class="trip-note-heading">{title}</h2>
                <div class="trip-note-context">{escape(context)}</div>
            </div>
        </div>
        """)
        note = st.text_area(
            'Notes', value=saved_note['note'] if saved_note else '',
            key=f'trip_note_text_{request_number}',
            height=124 if saved_note else 134, max_chars=TRIP_NOTE_LIMIT,
            label_visibility='collapsed' if saved_note else 'visible',
            placeholder='Add a note for this trip...',
        )
        length = len(note.encode('utf-16-le')) // 2
        st.html(f'<div class="trip-note-count">{length} / {TRIP_NOTE_LIMIT}</div>')
        if saved_note:
            created = saved_note['created_at']
            timestamp = f'{created:%d %b %Y}, {created:%I:%M %p}'.replace(', 0', ', ')
            st.html(f"""
            <div class="trip-note-byline"><span class="trip-note-symbol" aria-hidden="true">edit</span>
                Added by Shyam &nbsp; • &nbsp; {timestamp}
            </div>
            """)
        with st.container(key='trip_note_footer'):
            secondary, primary = st.columns(2, gap='small')
            if saved_note:
                remove = secondary.button('Delete Note', key='trip_note_delete', icon=':material/delete:')
            else:
                remove = False
                if secondary.button('Cancel', key='trip_note_cancel'):
                    if not close_active_dialog():
                        st.rerun()
                    return
            save = primary.button('Save Note', key='trip_note_save', type='primary')
        if remove or save:
            try:
                store.change_trip_note(request_number, user, None if remove else note)
            except ValueError as exc:
                st.error(str(exc))
            except SQLAlchemyError:
                st.error('Could not update the trip note. Please try again.')
            else:
                st.session_state.setdefault('_trip_note_changes', {})[request_number] = not remove
                components.html(_close_saved_note_script(request_number), height=0)


def _close_saved_note_script(request_number):
    refresh_key = json.dumps('st-key-trip_note_refresh_' + re.sub(r'[^a-zA-Z0-9_-]', '-', request_number))
    return '''<script>
(() => {
  const host = window.parent, doc = host.document;
  const dialog = window.frameElement?.closest('[role="dialog"]');
  const close = dialog?.querySelector('button[aria-label="Close"]');
  const refresh = doc.getElementsByClassName(''' + refresh_key + ''')[0]?.querySelector('button');

  host.__oneshotRemarksDirty = true;
  close?.click();
  refresh?.click();
})();
</script>'''


@st.dialog('Trip Notes', on_dismiss='ignore')
def _add_trip_note(store, user, request_number, context):
    _trip_note_editor(store, user, request_number, context, None)


@st.dialog('Trip Note', on_dismiss='ignore')
def _view_trip_note(store, user, request_number, context, note):
    _trip_note_editor(store, user, request_number, context, note)


def _show_trip_note(store, user, request_number, context):
    try:
        note = store.get_trip_note(request_number, user)
    except SQLAlchemyError:
        st.error('Could not load the trip note. Please try again.')
        return
    if note:
        _view_trip_note(store, user, request_number, context, note)
    else:
        _add_trip_note(store, user, request_number, context)
