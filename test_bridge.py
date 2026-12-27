"""Exercise template isolation, alpha validation and timing on local assets."""

import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from hf_bridge import composition, alpha_test
from reel import ff


class Bridge(unittest.TestCase):
    def test_label_is_data(self):
        text = composition("<script>&", 360, 640, 1)
        self.assertIn("&lt;script&gt;&amp;", text)
        self.assertNotIn("<script>", text)
        self.assertNotIn("://", text)
        with self.assertRaises(ValueError):
            composition("a", 360, 640, 0.1)

    def test_transparency(self):
        with TemporaryDirectory() as folder:
            out = Path(folder) / "matte.mov"
            for alpha in ("1", "0.75"):
                ff(
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=red@{alpha}:size=180x320:rate=30:d=1,format=rgba",
                    "-c:v",
                    "qtrle",
                    out,
                )
                with self.assertRaises(ValueError):
                    alpha_test(out)


if __name__ == "__main__":
    unittest.main()
