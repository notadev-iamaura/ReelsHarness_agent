"""Generated frames and labels only. Exercise both aspect ratios and compositing."""

import copy
import unittest

import numpy as np

import motion


def examples():
    return [
        dict(start=0.1, end=2, **g)
        for g in [
            {
                "kind": "arrow",
                "x": 0.3,
                "y": 0.4,
                "x2": 0.5,
                "y2": 0.25,
                "color": "#FF0000",
            },
            {"kind": "circle", "x": 0.5, "y": 0.32, "r": 0.12},
            {
                "kind": "card",
                "x": 0.47,
                "y": 0.31,
                "text": "산책길 입구",
                "detail": "왼쪽 계단 옆",
            },
            {
                "kind": "bars",
                "x": 0.46,
                "y": 0.28,
                "labels": ["첫 번째", "두 번째"],
                "values": [24, 48],
            },
            {
                "kind": "route",
                "points": [[0.2, 0.25], [0.5, 0.37], [0.62, 0.22], [0.7, 0.48]],
            },
        ]
    ]


class MotionTest(unittest.TestCase):
    def test_reusable_geometry_and_time(self):
        for g in examples():
            original = copy.deepcopy(g)
            motion.validate([g], 2)
            for w, h in [(360, 640), (1080, 1920), (1920, 1080)]:
                with self.subTest(kind=g["kind"], size=(w, h)):
                    box = motion.bounds(g, w, h)
                    x, y, x2, y2 = box
                    canvas = np.full((h, w, 3), 44, np.uint8)
                    motion.paint(canvas, [g], 0.08)
                    motion.paint(canvas, [g], 2)
                    self.assertTrue((canvas == 44).all())
                    motion.paint(canvas, [g], 0.2)
                    early = canvas.copy()
                    self.assertTrue(np.any(early != 44))
                    canvas.fill(44)
                    motion.paint(canvas, [g], 1.6)
                    self.assertTrue(np.any(canvas != early))
                    self.assertTrue(np.any(canvas[y:y2, x:x2] != 44))
                    canvas[y:y2, x:x2] = 44
                    self.assertTrue((canvas == 44).all())
            self.assertEqual(g, original)

    def test_composite_is_bgr_and_frame_local(self):
        g = examples()[0]
        first = np.zeros((640, 360, 3), np.uint8)
        motion.paint(first, [g], 1)
        self.assertTrue(np.any((first[..., 2] > 235) & (first[..., 0] < 10)))
        second = np.zeros_like(first)
        motion.paint(second, [g], 1)
        np.testing.assert_array_equal(first, second)

    def test_card_text_is_actually_drawn(self):
        g = examples()[2]
        frame = np.zeros((640, 360, 3), np.uint8)
        motion.paint(frame, [g], 0.7)
        other = np.zeros_like(frame)
        motion.paint(other, [dict(g, text="출구", detail="바로 앞")], 0.7)
        self.assertGreater(np.count_nonzero(other != frame), 100)

    def test_unsafe_and_malformed(self):
        arrow, circle, card, bars, route = examples()
        for g in [
            dict(arrow, kind="url"),
            dict(arrow, x=0.5, y=0.25),
            dict(arrow, start=-1),
            dict(arrow, end=3),
            dict(arrow, x=True),
            dict(circle, color="#abc"),
            dict(circle, r=float("nan")),
            dict(card, text=""),
            dict(card, text="hidden\ntext"),
            dict(card, detail=" " * 5),
            dict(card, command="test"),
            dict(bars, values=[0, 0]),
            dict(bars, values=[-1, 2]),
            dict(bars, values=[True, False]),
            dict(bars, labels=[]),
            dict(route, points=[[0.1, 0.1]] * 2),
            dict(route, points=[[0, 0], [2, 2]]),
        ]:
            with self.subTest(g=g), self.assertRaises(ValueError):
                motion.validate([g], 2)
        for g in [dict(circle, x=0.05), dict(card, y=0.87), dict(arrow, x2=0.96)]:
            with self.assertRaises(ValueError):
                motion.bounds(g, 1080, 1920)

    def test_overlap_is_half_open(self):
        g = examples()[1]
        with self.assertRaises(ValueError):
            motion.validate([g] * 4, 2)
        motion.validate([g] * 3 + [dict(g, start=2, end=3)], 3)


if __name__ == "__main__":
    unittest.main()
