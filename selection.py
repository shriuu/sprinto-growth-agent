"""The one selected company. Every screen reads and writes it, so choosing it anywhere changes it everywhere."""
import streamlit as st


def current(ids):
    """The selected company if this screen has it, otherwise the first one (without forgetting the selection)."""
    sel = st.session_state.get("company")
    return sel if sel in ids else (ids[0] if ids else None)


def _picked(key):
    if st.session_state.get(key) is not None:
        st.session_state["company"] = st.session_state[key]
        st.session_state["company_changed"] = True


def bind(key, ids):
    """Call just before a company picker: points it at the shared selection and returns the arguments it needs."""
    st.session_state[key] = current(ids)
    return {"key": key, "on_change": _picked, "args": (key,)}


def refresh_if_changed():
    """For pickers inside a self-updating panel: redraw the rest of the page too."""
    if st.session_state.pop("company_changed", False): st.rerun(scope="app")
