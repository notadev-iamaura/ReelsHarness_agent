"""Regression tests for timed caption overlays. Uses synthetic text only."""

import os
import unittest
from copy import deepcopy
from pathlib import Path

import numpy as np

import typography as typo

STYLE = {
    "text": "#FFFFFF",
    "accent": "#FFAA33",
    "labels": {"A": "#2299FF"},
    "baseline": 0.733,
}


def cue(**changes):
    q = {
        "text": "벌써 봄이 왔어!",
        "style": "line",
        "start": 1.0,
        "end": 2.5,
        "spans": [{"text": "봄", "at": 0.25, "motion": "pop", "color": "#FF6633"}],
    }
    return dict(q, **changes)


class Typography(unittest.TestCase):
    def test_pop_reveal_and_lock(self):
        q = cue(locked=True)
        saved = deepcopy(q)
        typo.validate(q, STYLE)
        before, peak, after = [
            typo.render(q, STYLE, 1080, t) for t in (1.249, 1.33, 1.6)
        ]
        self.assertEqual(q, saved)
        self.assertEqual(before[:2], after[:2])
        self.assertEqual(peak[2].shape, after[2].shape)
        pixels = [
            np.sum(np.all(g[2] == [51, 102, 255], axis=2))
            for g in (before, peak, after)
        ]
        self.assertEqual(pixels[0], 0)
        self.assertGreater(pixels[1], pixels[2])
        self.assertGreater(pixels[2], 0)
        # Steady words to the left of the pop are stationary, including shadows.
        for layer in (2, 3):
            np.testing.assert_array_equal(before[layer][:, :110], peak[layer][:, :110])
        self.assertIs(typo.render(q, STYLE, 1080, 2.15), after)
        self.assertIsNone(typo.render(q, STYLE, 1080, 2.5))

    def test_repeated_across_lines_and_label(self):
        q = cue(
            text="봄이야\n봄이야!",
            speaker="A",
            spans=[{"text": "봄", "occurrence": 2, "at": 0.3}],
        )
        first = typo.render(q, STYLE, 1080, 1.1)
        last = typo.render(q, STYLE, 1080, 1.4)
        mask = [np.all(g[2] == [255, 153, 34], axis=2) for g in (first, last)]
        self.assertTrue(mask[0][:60].any())  # label
        self.assertFalse(mask[0][80:].any())
        self.assertTrue(mask[1][-80:].any())

    def test_fade_and_syllables(self):
        q = cue(
            text="키위",
            spans=[
                {"text": "키", "at": 0.1, "motion": "fade"},
                {"text": "위", "at": 0.4, "motion": "reveal"},
            ],
        )
        self.assertIsNone(typo.render(q, STYLE, 360, 1.05))
        masks = [typo.render(q, STYLE, 360, 1 + t)[3] for t in (0.11, 0.25, 0.40)]
        self.assertLess(masks[0].sum(), masks[1].sum())
        self.assertLess(masks[1].sum(), masks[2].sum())
        self.assertEqual(masks[0].shape[2], 1)
        self.assertEqual(masks[0].dtype, np.float32)

    def test_title_and_fonts(self):
        for kind in ("sans", "serif", "hand", "light"):
            for width in (360, 1080):
                q = cue(style="title", text="새로운 계절\n봄 맞이", font=kind)
                x, y, color, alpha = typo.render(
                    q, dict(STYLE, night_mark=True), width, 1.55
                )
                self.assertTrue(0 < x < x + color.shape[1] <= width)
                self.assertTrue(0 < y < y + color.shape[0] <= width * 16 // 9)
                self.assertTrue(np.all((alpha >= 0) & (alpha <= 1)))
        folder = os.environ.get("REELS_FONT_DIR") or "/usr/share/fonts/opentype/noto"
        if not (Path(folder) / "FamilyHand.ttf").exists():
            self.assertIs(
                typo._face(folder, "hand", 52), typo._face(folder, "sans", 52)
            )

    def test_reject_unusable_markup(self):
        for s in (
            {"text": "밤"},
            {"text": "봄", "occurrence": True},
            {"text": "봄", "at": -0.01},
            {"text": "봄", "at": 1.5},
            {"text": "봄", "scale": float("nan")},
            {"text": "봄", "scale": 2},
            {"text": "봄", "motion": "spin"},
            {"text": "봄", "color": "red"},
            {"text": "봄", "replacement": "여름"},
        ):
            with self.subTest(s=s), self.assertRaises(ValueError):
                typo.validate(cue(spans=[s]), STYLE)
        for q in (
            cue(text="봄 봄"),
            cue(spans=[{"text": "봄"}, {"text": "봄이"}]),
            cue(position=0.85),
            cue(size=999),
            cue(font="../font.ttf"),
            cue(text="꽃" * 45, spans=[]),
        ):
            with self.subTest(q=q), self.assertRaises(ValueError):
                typo.validate(q, STYLE)


if __name__ == "__main__":
    unittest.main()
