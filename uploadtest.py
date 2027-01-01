"""The upload test: a plain Streamlit uploader with nothing of the app around it. Online, add ?uploadtest=1 to the address."""
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

import receiving


def show() -> None:
    st.set_page_config(page_title="Upload Test")
    receiving.lower_limit()
    ss, ctx = st.session_state, get_script_run_ctx()
    receiving.plain.add(ctx.session_id)
    receiving.watch(ctx.uploaded_file_mgr)
    st.title("Upload Test", anchor=False)
    st.write("Choose a video. It is only received, not opened or kept. The time runs from choosing the file until the server has all of it.")
    file = st.file_uploader(f"Video (up to {receiving.VIDEO_MB} MB)", type=list(receiving.VIDEO_TYPES), key=f"test_{ss.get('turn', 0)}")
    if file is not None:
        seconds, mb, peak = receiving.received.pop(file.file_id, (None, file.size / 1e6, receiving.memory_mb()))
        ctx.uploaded_file_mgr.remove_file(ctx.session_id, file.file_id)
        file.close()
        ss.tests = [*ss.get("tests", []), (mb, seconds, peak)]
        ss.turn = ss.get("turn", 0) + 1
        st.rerun()
    for n, (mb, seconds, peak) in reversed(list(enumerate(ss.get("tests", []), 1))):
        with st.container(border=True):
            st.markdown(f"**Test {n}**")
            size, time, memory = st.columns(3)
            size.metric("File Size", f"{mb:.1f} MB")
            time.metric("Total Time", "Not measured" if seconds is None else f"{seconds:.1f} s")
            memory.metric("Memory with the File", f"{peak:.0f} MB")
            if seconds:
                st.caption(f"Average speed: {mb * 8 / seconds:.0f} Mbps")
            if receiving.near_limit(peak):
                st.warning(f"Memory is close to the limit of {receiving.memory_limit_mb() or receiving.MOST_MEMORY:.0f} MB.")
    if not ss.get("tests"):
        st.caption(f"Memory before the first test: {receiving.memory_mb():.0f} MB")
