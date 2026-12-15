from pathlib import Path

from streamlit.testing.v1 import AppTest

_SECTION_ROUTES = {
    "bill_reader": "bill_management",
    "calculator": "bill_management",
    "bill_history": "bill_management",
    "bill_comparison": "bill_management",
    "analytics": "insights",
    "recommendations": "insights",
    "prediction": "insights",
    "future_bill": "insights",
}


def open_page(page: str, *, timeout: int = 15) -> AppTest:
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(str(app_path)).run(timeout=timeout)
    if page != "dashboard":
        route = _SECTION_ROUTES.get(page, page)
        app.switch_page(str(app_path.parent / "pages" / f"{route}.py")).run(timeout=timeout)
    return app

