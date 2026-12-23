"""Tests for the window's theme: every text stays readable on its background."""

import pytest

from invisible_friend.gui.theme import PALETTE, TEXT_PAIRS, blend, contrast_ratio


@pytest.mark.parametrize(("foreground", "background"), TEXT_PAIRS)
def test_every_text_pair_clears_wcag_aa(foreground: str, background: str) -> None:
    """4.5:1 is the WCAG AA minimum for body text."""
    assert contrast_ratio(foreground, background) >= 4.5


def test_contrast_ratio_spans_one_to_twenty_one() -> None:
    """Identical colours score 1; black on white scores 21."""
    assert contrast_ratio("#FFFFFF", "#FFFFFF") == pytest.approx(1.0)
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0)


def test_blend_goes_from_one_colour_to_the_other() -> None:
    """The header's sky is a blend between its two ends."""
    assert blend(PALETTE["sky_top"], PALETTE["sky_bottom"], 0) == PALETTE["sky_top"]
    assert blend(PALETTE["sky_top"], PALETTE["sky_bottom"], 1) == PALETTE["sky_bottom"]
    assert blend("#000000", "#FFFFFF", 0.5) == "#808080"
