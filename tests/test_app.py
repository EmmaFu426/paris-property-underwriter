"""The app runs end to end on the offline sample data, for both property types and both price modes."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.mark.parametrize("mode", ["Whole building", "Single flat"])
@pytest.mark.parametrize("price_mode", [0, 1])
def test_answers(mode, price_mode):
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    at.sidebar.radio[0].set_value(mode).run()
    at.sidebar.radio[1].set_value(at.sidebar.radio[1].options[price_mode]).run()
    at.sidebar.toggle[0].set_value(True).run()
    assert not at.exception
    summary = [i.value for i in at.info if "you need" in i.value]
    assert summary and "a month" in summary[0]
    assert any(m.value.startswith("### ") for m in at.markdown)
