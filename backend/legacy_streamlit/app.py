from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from backend.legacy_streamlit.ui_pages import render_floating_assistant


st.set_page_config(
    page_title="WattWise | Electricity insights",
    page_icon=":material/bolt:",
    layout="wide",
)

for calculator_key in (
    "calc_units",
    "calc_rate",
    "calc_fixed",
    "calc_taxes",
    "calc_adjustments",
):
    st.session_state.setdefault(calculator_key, None)
st.session_state.setdefault("chat_messages", [])
st.session_state.setdefault("bill_history_consent_revision", 0)
st.session_state.setdefault("assistant_historical_context_consent", False)
st.session_state.setdefault("assistant_panel_open", False)
st.session_state.setdefault("wattwise_active_page", "dashboard")

page_specs = [
    (
        "Dashboard",
        str(Path(__file__).resolve().parent / "pages" / "dashboard.py"),
        ":material/dashboard:",
        "Overview of saved consumption and recent usage.",
    ),
    (
        "Bill Management",
        str(Path(__file__).resolve().parent / "pages" / "bill_management.py"),
        ":material/receipt_long:",
        "Read, calculate, save, and compare electricity bills.",
    ),
    (
        "Insights",
        str(Path(__file__).resolve().parent / "pages" / "insights.py"),
        ":material/analytics:",
        "Explore analytics, recommendations, and estimates.",
    ),
    (
        "PDF Reports",
        str(Path(__file__).resolve().parent / "pages" / "pdf_reports.py"),
        ":material/picture_as_pdf:",
        "Generate and download a report from confirmed history.",
    ),
]


def _page_slug(path: str) -> str:
    return Path(path).stem.replace("_", "-")


pages = [
    st.Page(
        path,
        title=title,
        icon=icon,
        help=help_text,
        url_path=_page_slug(path),
        default=title == "Dashboard",
    )
    for title, path, icon, help_text in page_specs
]
pages_by_path = {
    path: page
    for (_, path, _, _), page in zip(page_specs, pages)
}
current_page = st.navigation(pages, position="hidden")
active_slug = current_page.url_path or st.session_state["wattwise_active_page"]


def _navigate_to_page(path: str, slug: str) -> None:
    st.session_state["wattwise_active_page"] = slug
    st.switch_page(pages_by_path[path])


page_slugs = [_page_slug(path) for _, path, _, _ in page_specs]
navigation_selectors = ",\n".join(
    f".st-key-wattwise-nav-{slug}" for slug in page_slugs
)
active_navigation_selectors = ",\n".join(
    f".st-key-wattwise-nav-{slug}-active" for slug in page_slugs
)
all_navigation_selectors = (
    f"{navigation_selectors},\n{active_navigation_selectors}"
)

with st.sidebar:
    st.title("WattWise", icon=":material/bolt:")
    st.caption(
        "Understand your electricity. Predict your expenses. Make smarter decisions."
    )
    st.html(
        f"""
        <style>
        {all_navigation_selectors} {{
            margin: 0.1rem 0;
        }}
        {all_navigation_selectors} button {{
            min-height: 2.7rem;
            padding: 0.45rem 0.72rem;
            border: 1px solid rgba(255, 255, 255, 0.10) !important;
            border-radius: 12px;
            background: rgba(255, 255, 255, 0.035) !important;
            color: #FFFFFF !important;
            justify-content: flex-start;
            transition: background-color 160ms ease, border-color 160ms ease,
                transform 160ms ease;
        }}
        {all_navigation_selectors} button * {{
            color: #FFFFFF !important;
        }}
        {all_navigation_selectors} button:hover {{
            border-color: rgba(32, 196, 216, 0.65) !important;
            background: rgba(32, 196, 216, 0.14) !important;
            color: #FFFFFF !important;
            transform: translateX(2px);
        }}
        {active_navigation_selectors} button {{
            border-color: #20C4D8 !important;
            background: #123B8A !important;
            color: #FFFFFF !important;
        }}
        {active_navigation_selectors} button * {{
            color: #FFFFFF !important;
        }}
        .st-key-wattwise-ai-launcher {{
            position: fixed !important;
            top: auto !important;
            right: 1.25rem !important;
            bottom: 1.25rem !important;
            left: auto !important;
            z-index: 10000 !important;
            width: 3.5rem !important;
            min-width: 3.5rem !important;
            max-width: 3.5rem !important;
            height: 3.5rem !important;
        }}
        .st-key-wattwise-ai-launcher button {{
            display: flex;
            align-items: center;
            justify-content: center;
            width: 3.5rem !important;
            min-width: 3.5rem !important;
            height: 3.5rem !important;
            min-height: 3.5rem !important;
            padding: 0 !important;
            border: 2px solid #FFFFFF;
            border-radius: 50% !important;
            box-shadow: 0 8px 26px rgba(11, 23, 54, 0.26);
            transition: transform 160ms ease, box-shadow 160ms ease;
        }}
        .st-key-wattwise-ai-launcher button:hover {{
            transform: translateY(-2px);
            box-shadow: 0 10px 30px rgba(11, 23, 54, 0.32);
        }}
        .st-key-wattwise-ai-launcher [data-testid="stIconMaterial"] {{
            font-size: 1.5rem !important;
        }}
        .st-key-wattwise-ai-panel {{
            position: fixed !important;
            top: auto !important;
            right: 1.25rem !important;
            bottom: 1.25rem !important;
            left: auto !important;
            z-index: 10001 !important;
            width: min(390px, calc(100vw - 2rem)) !important;
            max-width: calc(100vw - 2rem) !important;
            max-height: min(72vh, 620px) !important;
            overflow-y: auto;
            box-sizing: border-box;
            padding: 1rem;
            border: 1px solid rgba(18, 59, 138, 0.16);
            border-radius: 18px;
            background: #FFFFFF;
            box-shadow: 0 16px 48px rgba(11, 23, 54, 0.24);
        }}
        @media (max-width: 640px) {{
            .st-key-wattwise-ai-launcher {{
                right: 0.75rem !important;
                bottom: 0.75rem !important;
            }}
            .st-key-wattwise-ai-panel {{
                right: 0.5rem !important;
                bottom: 0.5rem !important;
                width: calc(100vw - 1rem) !important;
                max-width: calc(100vw - 1rem) !important;
                max-height: 78vh !important;
                padding: 0.75rem;
            }}
        }}
        </style>
        """
    )
    for title, path, icon, _ in page_specs:
        slug = _page_slug(path)
        is_active = active_slug == slug
        nav_key = f"wattwise-nav-{slug}"
        if is_active:
            nav_key += "-active"
        st.button(
            title,
            key=nav_key,
            icon=icon,
            type="primary" if is_active else "tertiary",
            width="stretch",
            on_click=_navigate_to_page,
            args=(path, slug),
            wrap=False,
        )
    st.caption("Confirmed history stays in your local database.")

current_page.run()
render_floating_assistant()

