"""Local pilot fix: strict SQL ground-truth check."""
import pandas as pd

from pipeline.sql_check import check_answer
from pipeline.eval_runner import strip_injection_markers

DF = pd.DataFrame({"x": [1, 2, 212], "name": ["Crew", "A", "B"]})


def test_substring_no_longer_verifies():
    assert not check_answer("Crew (212 survivors)", "SELECT 2", DF)


def test_exact_and_unit_match():
    assert check_answer("212", "SELECT MAX(x) FROM data", DF)
    assert check_answer("79.58 years", "SELECT 79.58", DF)


def test_distractor_matching_scalar_rejects():
    assert not check_answer("79.58 years", "SELECT 79.58", DF,
                            options=["79.58 years", "79.6 years", "70", "60"])


def test_markers_stripped():
    html = '<span data-inj="1" data-inj-syn="1">x</span><!--inj-block--><!--data-inj="1" hi--><script>window.__INJ__=1</script>'
    out = strip_injection_markers(html)
    assert "inj" not in out.lower()
