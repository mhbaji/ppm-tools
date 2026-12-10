"""Aturan hitung indikator (dev1 D5, D8, D9)."""

from decimal import Decimal

import pytest

from app.indicator_rules import (
    achievement_category,
    achievement_percentage,
    effective_target,
    latest_period_achievement,
)


@pytest.mark.parametrize(
    ("target", "achievement", "polarity", "expected"),
    [
        (100, 95, "positif", Decimal("95.00")),
        (70, 70, "positif", Decimal("100.00")),
        (Decimal("69.82"), Decimal("63.94"), "positif", Decimal("91.58")),
        (10, 8, "negatif", Decimal("125.00")),  # kemiskinan turun melebihi target
        (8, 10, "negatif", Decimal("80.00")),
        (0, 5, "positif", None),  # pembagi 0
        (5, 0, "negatif", None),
        (None, 5, "positif", None),
        (5, None, "positif", None),
        ("Baik", 5, "positif", None),  # target kualitatif
    ],
)
def test_achievement_percentage(target, achievement, polarity, expected):
    assert achievement_percentage(target, achievement, polarity) == expected


def test_unknown_polarity_is_rejected():
    with pytest.raises(ValueError):
        achievement_percentage(1, 1, "netral")


@pytest.mark.parametrize(
    ("percentage", "code"),
    [
        (Decimal("120"), "sangat_tinggi"),
        (Decimal("91"), "sangat_tinggi"),
        (Decimal("90.99"), "tinggi"),
        (Decimal("76"), "tinggi"),
        (Decimal("75.99"), "sedang"),
        (Decimal("66"), "sedang"),
        (Decimal("65.99"), "rendah"),
        (Decimal("51"), "rendah"),
        (Decimal("50.99"), "sangat_rendah"),
        (Decimal("0"), "sangat_rendah"),
    ],
)
def test_permendagri_86_categories(percentage, code):
    assert achievement_category(percentage)[0] == code


def test_category_of_unknown_percentage_is_none():
    assert achievement_category(None) is None


def test_effective_target_prefers_own_then_reference():
    own = effective_target((Decimal("12"), None), (Decimal("10"), None))
    assert (own.value, own.inherited) == (Decimal("12"), False)

    inherited = effective_target(None, (Decimal("10"), None))
    assert (inherited.value, inherited.inherited) == (Decimal("10"), True)

    blank_row = effective_target((None, ""), (None, "Baik"))
    assert (blank_row.text_value, blank_row.inherited) == ("Baik", True)

    assert effective_target(None, None).is_empty


def test_latest_period_achievement_skips_empty_periods():
    assert latest_period_achievement([(1, 70), (2, 72), (3, None)]) == (2, Decimal("72"))
    assert latest_period_achievement([(3, Decimal("83")), (2, 81)]) == (3, Decimal("83"))
    assert latest_period_achievement([(1, None)]) is None
    assert latest_period_achievement([]) is None
