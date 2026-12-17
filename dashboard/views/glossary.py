import streamlit as st
from components.theme import FLAG_LABELS, GLOSSARY, PALETTE, STATUS_COLORS, intro, pill


def render(s, ctx):
    st.header("Glossary")
    intro("Plain-language explanations of every term used in this dashboard.")
    terms = list(GLOSSARY.items())
    for start in range(0, len(terms), 3):
        cols = st.columns(3)
        for k, (col, (term, text)) in enumerate(zip(cols, terms[start : start + 3], strict=False)):
            col.markdown(f'<div class="card" style="--accent:{PALETTE[(start + k) % len(PALETTE)]}"><div class="value" '
                         f'style="font-size:1.05rem">{term}</div><div style="color:#33474c;margin-top:0.3rem">{text}</div></div>',
                         unsafe_allow_html=True)  # fmt: skip
        st.write("")
    st.subheader("Quality groups")
    st.markdown(" ".join(pill(k, v) for k, v in STATUS_COLORS.items()), unsafe_allow_html=True)
    st.subheader("Quality notes you may see")
    for note in sorted(set(FLAG_LABELS.values())):
        st.markdown(f"- {note}")
