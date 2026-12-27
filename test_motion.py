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


def spatial_examples():
    return [
        dict(start=0.1, end=2, x=0.47, y=0.42, size=0.5, **g)
        for g in [
            {"kind": "pin3d"},
            {"kind": "object3d", "shape": "cube"},
            {"kind": "object3d", "shape": "octahedron"},
            {
                "kind": "route3d",
                "points": [[0.1, 0.7], [0.45, 0.15], [0.9, 0.6]],
                "camera": {"yaw": [-25, 35], "pitch": [50, 35], "distance": [5, 4]},
            },
        ]
    ]


class MotionTest(unittest.TestCase):
    def test_reusable_geometry_and_time(self):
        for g in examples() + spatial_examples():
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

    def test_depth_independent_of_draw_order(self):
        red = (242, 23, 56)
        blue = (21, 56, 234)
        front = [(0, 0, 0.7), (42, 0, 0.1), (0, 42, 0.7)]
        rear = [(0, 0, 0.4), (42, 0, 0.4), (0, 42, 0.4)]
        # The triangles intersect. A simple near-to-far sort cannot handle this.
        faces = [(front, red), (rear, blue)]
        for order in (faces, faces[::-1]):
            rgba = np.zeros((44, 44, 4), np.uint8)
            depth = np.zeros((44, 44), np.float32)
            for points, color in order:
                motion._raster(rgba, depth, points, color)
            self.assertEqual(tuple(rgba[2, 2, :3]), red)
            self.assertEqual(tuple(rgba[2, 30, :3]), blue)

    def test_orbit_and_dolly(self):
        g = spatial_examples()[1]
        fixed = {"yaw": [26, 26], "pitch": [28, 28], "distance": [6, 6]}

        def render(pair):
            return motion._scene(dict(g, camera=fixed), 160, 160, pair)

        before = render(0)
        np.testing.assert_array_equal(before, render(1))
        fixed["distance"] = [6, 4]
        close = render(1)
        self.assertGreater(
            np.count_nonzero(close[..., 3] > 128),
            2 * np.count_nonzero(before[..., 3] > 128),
        )
        fixed["yaw"] = [26, -30]
        self.assertTrue(np.any(render(1) != close))

    def test_spatial_bounds_preserve_ink(self):
        for g in spatial_examples():
            for yaw, pitch in [(0, 5), (45, 36), (180, 80), (-130, 18)]:
                g["camera"] = {
                    "yaw": [yaw, yaw],
                    "pitch": [pitch, pitch],
                    "distance": [3.8, 3.8],
                }
                layer = motion._scene(g, 112, 112, 0.5)
                self.assertFalse(
                    layer[[0, -1], :, 3].any() or layer[:, [0, -1], 3].any()
                )

    def test_spatial_schema(self):
        pin, cube, _, route = spatial_examples()
        for bad in [
            dict(pin, size=1),
            dict(pin, size=None),
            dict(pin, camera={"fov": [2, 10]}),
            dict(cube, shape="sphere"),
            dict(route, camera={"yaw": [0, float("inf")]}),
            dict(route, points=[[0, 0], [1, 2]]),
            dict(pin, camera={"pitch": 10}),
            dict(pin, camera={"distance": [0, 8]}),
            dict(route, shape="cube"),
        ]:
            with self.subTest(g=bad), self.assertRaises(ValueError):
                motion.validate([bad], 2)


if __name__ == "__main__":
    unittest.main()
