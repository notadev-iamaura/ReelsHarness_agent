"""Exercise cold restore with a moved source, a private ZIP and synthetic footage."""

from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import zipfile

import agent
import pack
import provenance
import reel
import start
from verify import media


def reject(call, reason):
    try:
        call()
    except ValueError as exc:
        assert reason in str(exc), exc
    else:
        raise AssertionError(reason)


def run():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        work = root / "edit"
        source = work / "media" / "clip.mp4"
        source.parent.mkdir(parents=True)
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=360x640:rate=30:duration=1",
            "-f",
            "lavfi",
            "-i",
            "anoisesrc=d=1:r=24000:amplitude=0.005:seed=7",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            source,
        )
        raw = work / "raw.json"
        start.create(raw, [source])
        job = agent.read(raw)
        job["clips"][0]["cues"] = [
            dict(id="intro", start=0, end=0.5, style="title", text="장면")
        ]
        snapshot = work / "base.json"
        agent.save(raw, snapshot, job, None, [])
        child, edits = agent.plan(
            job,
            dict(
                base=agent.projectid(job),
                changes=[dict(clip="cut01", cue="intro", set=dict(text="첫 장면"))],
            ),
            work,
        )
        project = work / "edited.json"
        agent.save(snapshot, project, child, agent.projectid(job), edits)
        before = work / "before.mp4"
        reel.render(child, work, before, 360, False)
        report_path = before.with_suffix(".report.json")
        report = agent.read(report_path)
        env = report["environment"]
        assert env["tools"]["ffmpeg"]["version"]
        assert env["fonts"]["NotoSansCJK-Bold.ttc"]["sha256"]
        assert env["packages"]["numpy"]["version"]
        assert env["fingerprint"] == provenance.fingerprint(env)
        assert report["sourceSizes"]["src01"] == source.stat().st_size
        reject(
            lambda: provenance.compare(dict(env, python="changed"), reel.FONT),
            "invalid environment fingerprint",
        )
        archive = root / "private.zip"
        pack.pack(project, before, archive)
        with zipfile.ZipFile(archive) as z:
            assert "media/clip.mp4" not in z.namelist()
            assert not any(item.endswith(".f32") for item in z.namelist())

        approved = root / "approved"
        approved.mkdir()
        (approved / "clip.mp4").write_bytes(bytes(source.stat().st_size))
        (approved / "link.mp4").symlink_to(source)
        restored = root / "restored"
        restored.mkdir()
        reject(lambda: pack.restore(archive, restored, approved), "matching source")
        assert not list(restored.iterdir())
        source.rename(approved / "moved.mp4")
        with patch.object(pack, "FONT", root / "absent-fonts"):
            reject(lambda: pack.restore(archive, restored, approved, True), "fonts")
        assert not list(restored.iterdir())
        assert pack.restore(archive, restored, approved, True) == child["sources"]
        assert agent.load(restored / "project.json") == child
        assert (
            reel.sha(restored / "media" / "clip.mp4")
            == child["sources"]["src01"]["sha256"]
        )
        # Check that a cold render produces identical video and audio, rather
        # than simply replaying the archived video-only segment.
        (restored / ".cache").rename(restored / ".saved")
        after = restored / "after.mp4"
        reel.render(agent.load(restored / "project.json"), restored, after, 360, False)
        assert not agent.read(after.with_suffix(".report.json"))["shots"][0]["reused"]
        assert all(media(before, kind) == media(after, kind) for kind in ("v", "a"))
        assert (
            before.with_suffix(".srt").read_bytes()
            == after.with_suffix(".srt").read_bytes()
        )
        # A matching older report can still restore without an environment.
        report = agent.read(after.with_suffix(".report.json"))
        for key in ("environment", "sourceSizes"):
            del report[key]
        old = root / "legacy.zip"
        # The original is now at a different location. Build the legacy
        # fixture from the successfully restored project.
        after.with_suffix(".report.json").write_text(json.dumps(report))
        pack.pack(restored / "project.json", after, old)
        warning = io.StringIO()
        with redirect_stderr(warning):
            pack.restore(old, root / "legacy", approved)
        assert "unrecorded" in warning.getvalue()
    print(
        "PASS restored edit, bounded source search, environment guards and cold AV equality"
    )


if __name__ == "__main__":
    run()
