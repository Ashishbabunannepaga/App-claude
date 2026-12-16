"""Unit checks for the rules-based policy health grading."""

from decimal import Decimal

import pytest

from app.services.health_check import _co_pay, _ped


@pytest.mark.parametrize(
    "text", ["No waiting period", "Nil", "Covered from day 1", "0 months", "No waiting for pre-existing diseases"]
)
def test_ped_without_a_waiting_period_is_strong(text):
    grade, detail = _ped(text)
    assert grade == "strong" and "no waiting period" in detail


@pytest.mark.parametrize("text,grade", [("24 months", "strong"), ("48 months", "attention"), ("3 years", "attention")])
def test_ped_waiting_months(text, grade):
    assert _ped(text)[0] == grade


def test_ped_unclear_text_still_needs_attention():
    assert _ped("As per policy wording")[0] == "attention"


def test_ped_month_count_wins_over_an_unrelated_no_wait_phrase():
    assert _ped("No waiting for accidents; pre-existing diseases after 48 months")[0] == "attention"


def test_decimal_copay_reads_without_trailing_zeros():
    assert f"{float(Decimal('10.00')):g}" == "10"
    assert _co_pay("10% co-payment")[1] == "You pay 10% of every claim yourself."
