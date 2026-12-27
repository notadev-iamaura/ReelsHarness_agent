"""Local synthetic design checks. Uses no real footage, names or metrics."""

import copy
import json
import unittest

import numpy as np

import design


class DesignTest(unittest.TestCase):
    def setUp(self):
        self.cue = dict(
            style="line",
            text="같이 가자!",
            start=0,
            end=2,
            spans=[dict(text="같이", at=0.1, motion="pop")],
        )
        self.style = dict(labels={"A": "#AEFFFF", "B": "#FCABBB"})

    def test_presets_and_moods(self):
        self.assertEqual(len(design.PRESETS), 7)
        results = set()
        for name in design.PRESETS:
            cue, sty = design.resolve(self.cue, dict(self.style, design=name))
            results.add((cue["font"], cue["size"], sty["text"], sty["accent"]))
            self.assertEqual(sty["accent"], cue["spans"][0]["color"])
            for mood in design.EMOTIONS:
                cue, sty = design.resolve(
                    dict(self.cue, emotion=mood), dict(self.style, design=name)
                )
                self.assertEqual(cue["text"], self.cue["text"])
                self.assertEqual(cue["spans"][0]["at"], 0.1)
                self.assertEqual(cue["spans"][0]["color"], sty["accent"])
        self.assertEqual(len(results), 7)

    def test_overrides_and_immutability(self):
        q = dict(
            self.cue,
            speaker="A",
            color="#112233",
            font="light",
            size=77,
            emotion="urgent",
        )
        q["spans"].append(dict(text="가자", color="#AA1122"))
        original = copy.deepcopy((q, self.style))
        resolved, sty = design.resolve(q, self.style)
        for k in ("text", "speaker", "font", "color", "size", "start", "end"):
            self.assertEqual(resolved[k], q[k])
        self.assertEqual(resolved["spans"][0]["color"], self.style["labels"]["A"])
        self.assertEqual(resolved["spans"][1]["color"], "#AA1122")
        sty["labels"]["A"] = "#AAAABB"
        resolved["spans"].clear()
        self.assertEqual(original, (q, self.style))

    def test_legibility_and_roles(self):
        q = dict(self.cue, emotion="playful")
        self.assertEqual(design.resolve(q, self.style)[0]["font"], "hand")
        self.assertEqual(
            design.resolve(dict(q, end=0.3), self.style)[0]["font"], "sans"
        )
        self.assertEqual(
            design.resolve(q, dict(design="information"))[0]["font"], "sans"
        )
        title = design.resolve(dict(q, style="title"), self.style)[0]
        self.assertNotIn("color", title)
        self.assertNotIn("size", title)
        self.assertEqual(title["font"], "sans")
        cue, style = design.resolve(
            dict(self.cue, style="aside", emotion="warm"), self.style
        )
        self.assertEqual(cue["font"], "serif")
        self.assertEqual(cue["color"], style["accent"])

    def test_reject_bad_inputs(self):
        for mistake in [
            dict(emotion="guess"),
            dict(speaker="C"),
            dict(size=19),
            dict(color="#123"),
            dict(font="external"),
            dict(spans=42),
            dict(spans=[dict(text="x", color="invalid")]),
        ]:
            with self.assertRaises(ValueError):
                design.resolve(dict(self.cue, **mistake), self.style)
        with self.assertRaises(ValueError):
            design.resolve(self.cue, {"design": "unknown"})


class ContrastTest(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((80, 110, 3), 255, np.uint8)
        self.colour = np.full((30, 70, 3), 255, np.float32)
        self.alpha = np.zeros((30, 70, 1), np.float32)
        self.alpha[8:-8, 10:-10] = 1
        self.graphic = (15, 10, self.colour, self.alpha)

    def test_bright_footage(self):
        result = design.protect(self.frame, self.graphic)
        json.dumps(result, allow_nan=False)
        self.assertAlmostEqual(result["contrast_before"], 1)
        self.assertTrue(result["adjusted"])
        self.assertFalse(result["review"])
        self.assertGreaterEqual(result["contrast_after"], 4.5)
        self.assertEqual(self.frame[21, 17, 0], 255)
        # The halo must extend *outside* the solid ink silhouette.
        self.assertLess(self.frame[21, 24, 0], 255)
        self.assertEqual(self.colour.min(), 255)

    def test_unmodified_if_already_legible(self):
        self.frame[:] = 0
        result = design.protect(self.frame, self.graphic)
        self.assertFalse(result["adjusted"])
        self.assertAlmostEqual(result["contrast_after"], 21, places=4)
        self.assertFalse(self.frame.any())

    def test_mixed_colours_and_actual_location(self):
        self.frame[10:40, 15:50] = 0
        self.colour[:, :35] = 0
        result = design.protect(self.frame, self.graphic)
        self.assertAlmostEqual(result["background_luma"], 0.5)
        self.assertGreaterEqual(result["contrast_after"], 4.5)
        self.assertGreater(self.frame[21, 40, 0], 0)
        self.assertLess(self.frame[21, 61, 0], 255)
        self.assertFalse(result["review"])

    def test_transparent_and_invalid(self):
        self.assertEqual(design.protect(self.frame, None)["samples"], 0)
        self.alpha[:] = 0.12
        self.assertEqual(design.protect(self.frame, self.graphic)["samples"], 0)
        with self.assertRaises(ValueError):
            design.protect(self.frame, (-1, 0, self.colour, self.alpha))
        with self.assertRaises(ValueError):
            design.protect(self.frame, (99, 10, self.colour, self.alpha))

    def test_linear_light_and_colour_channels(self):
        self.frame[:] = (0, 0, 255)
        self.colour[:] = (0, 0, 255)
        result = design.protect(self.frame, self.graphic)
        self.assertAlmostEqual(result["background_luma"], 0.2126, places=5)
        self.assertGreaterEqual(result["contrast_after"], 4.5)
        self.assertLess(self.frame[21, 40, 2], 255)
        self.assertEqual(self.frame[21, 40, 0], 0)


if __name__ == "__main__":
    unittest.main()
