"""New family projects get consistent labels without affecting existing work."""

import json
import tempfile
from pathlib import Path
import preferences
import reel
import start


def run():
    with tempfile.TemporaryDirectory() as tmp:
        r = Path(tmp).resolve()
        reel.ff("-f", "lavfi", "-i", "color=blue:s=180x320:d=1", r / "x.mp4")
        start.create(r / "p.json", [r / "x.mp4"])
        p = json.loads((r / "p.json").read_text())
        p["clips"][0]["cues"] = [
            dict(
                start=0,
                end=1,
                id="a",
                style="line",
                text="안녕",
                speaker="A",
                show_label=False,
            )
        ]
        settings = r / "private.json"
        settings.write_text(
            json.dumps({"schema": 1, "family": {"labels": {"A": "#010203"}}})
        )
        cfg = preferences.settings(settings, "family")
        assert not preferences.settings(settings, "commercial")
        raw = preferences.apply(p, "family", cfg)
        assert raw["style"]["labels"]["A"] == "#010203"
        reel.validate(raw, r)
        raw["clips"][0]["cues"][0]["show_label"] = False
        try:
            reel.validate(raw, r)
        except ValueError as exc:
            assert "speaker label" in str(exc)
        else:
            raise AssertionError("missing name accepted")
        reel.validate(p, r)
        assert not reel.diary(preferences.apply(p, "commercial", {})["style"])
    print("PASS new family labels, legacy and commercial defaults")


if __name__ == "__main__":
    run()
