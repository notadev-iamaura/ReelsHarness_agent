"""Story comparison, selection and playback QA using only generated footage."""

import copy
import tempfile
import unittest
from pathlib import Path

import agent
import continuity
import discovery
import intake
import quality
import reel
import story
import storyboard as sb
import workflow


def idea(key, rating):
    context = "둘이 탁자에서 종이배를 접는다"
    return dict(
        context=context,
        question={
            "A": "누가 먼저 접을까?",
            "B": "종이를 건네면 무엇을 할까?",
            "C": "한 번 더 보여 달라고 할까?",
        }[key],
        goal="혼자 접어 보기",
        choice=dict(beat=key + "01", observed="종이를 건넨다"),
        response=dict(beat=key + "02", observed="따라 접는다"),
        after=dict(beat=key + "03", observed="한 장 더 꺼낸다"),
        next="다음에 역할을 바꿀까?",
        ratings=dict.fromkeys(story.WEIGHTS, rating),
    )


class StoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = cls.root = Path(temp.name).resolve()
        src = root / "sample.mp4"
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=180x320:rate=30:duration=3",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=24000:cl=mono:d=3",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            src,
        )
        p = sb.index(root / "scan.json", [src], story_mode=True)
        p["subject"] = "종이접기 연습"
        p["sources"]["S01"].update(scene="합성 테스트", speech="use")
        p["dialogue"]["q"] = dict(
            source="S01",
            start=0.85,
            end=1.35,
            status="checked",
            text="연습",
            speaker="A",
        )
        for i, k in enumerate("ABC"):
            p["options"].append(
                dict(
                    id=k,
                    title="시안 " + k,
                    angle="관점 " + k,
                    ending="다음 종이",
                    story=idea(k, [8, 9, 9][i]),
                    beats=[
                        dict(
                            source="S01",
                            at=0.1 + i * 0.1,
                            seconds=0.3,
                            label="도입",
                            action="손을 본다",
                            copy="연습",
                        ),
                        dict(
                            source="S01",
                            at=1.0,
                            seconds=0.2,
                            label="시도",
                            action="두 손",
                            quote="q",
                            keep=[0.7, 1.6],
                        ),
                        dict(
                            source="S01",
                            at=2.1,
                            seconds=0.2,
                            label="반응",
                            action="종이만 본다",
                            visual_only=True,
                            keep=[2, 2.8],
                        ),
                    ],
                )
            )
        cls.p = p

    def test_protected_boundary_and_board_duration(self):
        # The chosen frame can coincide with the very beginning of a protected shot.
        beat = dict(at=3.3, keep=[3.3, 5.5], seconds=0.25)
        self.assertEqual(continuity.shot_window(beat, None, 6), (3.3, 5.5))
        shots = self.p["options"][0]["beats"]
        self.assertAlmostEqual(sb.board_seconds(self.p, shots[1]), 0.9)
        self.assertAlmostEqual(sb.board_seconds(self.p, shots[2]), 0.8)
        self.assertAlmostEqual(sum(sb.board_seconds(self.p, b) for b in shots), 2.0)
        self.assertAlmostEqual(sb.board_seconds(self.p, dict(shots[0], seconds=10)), 3)

    def test_compare(self):
        r = sb.checkboards(self.p, self.root, comparing=True)
        self.assertEqual(r["leaders"], ["B", "C"])
        self.assertEqual(r["ranking"][-1]["score"], 80)
        self.assertEqual(sum(r["ranking"][0]["points"].values()), 90)
        self.assertEqual(story.score(dict.fromkeys(story.WEIGHTS, 10))["score"], 100)
        self.assertEqual(
            story.score(dict.fromkeys(story.WEIGHTS, 0) | {"series": 10})["score"],
            5,
        )
        self.assertFalse(self.p["recommend"])

    def test_rejections(self):
        for bad in (True, -1, 11, 2.5, "9", None):
            with self.assertRaises(ValueError):
                story.score(dict.fromkeys(story.WEIGHTS, 8) | {"goal": bad})
        for kind in (
            "order",
            "reference",
            "missing",
            "after",
            "duplicate",
            "unknown",
            "visual",
            "range",
            "time",
            "unverified",
            "guess",
        ):
            p = copy.deepcopy(self.p)
            option = p["options"][0]
            card = option["story"]
            b = option["beats"][-1]
            if kind == "order":
                card["after"]["beat"] = "A01"
            if kind == "reference":
                card["response"]["beat"] = "Z00"
            if kind == "missing":
                option.pop("story")
            if kind == "after":
                card["response"] = None
            if kind == "duplicate":
                card["question"] = p["options"][1]["story"]["question"]
            if kind == "unknown":
                card["after"]["observed"] = " "
            if kind == "visual":
                b["copy"] = "test"
            if kind == "range":
                b["keep"] = [2.5, 3]
            if kind == "time":
                b["at"] = 0.4
                b.pop("keep")
            if kind == "unverified":
                p["dialogue"]["q"]["status"] = "uncertain"
            if kind == "guess":
                card["goal"] = ""
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                sb.checkboards(p, self.root, comparing=True)

    def test_no_invented_reaction_or_next(self):
        p = copy.deepcopy(self.p)
        card = p["options"][0]["story"]
        card.update(after=None, response=None, goal="", next="")
        card["ratings"].update(series=0, goal=0, interaction=0)
        self.assertTrue(sb.checkboards(p, self.root, comparing=True))
        self.assertNotIn("visible_after", story.checks(card))
        self.assertNotIn("visible_response", story.checks(card))

    def test_from_intake(self):
        root = self.root
        pending = dict(
            vid=dict(id="vid", captured_at="2026-02-02T01:00:00Z", kind="video")
        )
        batch = root / "batch"
        inv = root / "inv.json"
        paths = root / "paths.json"
        discovery.save(
            inv, dict(schema=1, pending=pending, last_run="2026-02-02T02:00:00Z")
        )
        discovery.save(paths, dict(vid="sample.mp4"))
        intake.prepare(inv, paths, batch, story_mode=True)
        reviews = discovery.read(batch / "reviews.json")
        key = next(iter(reviews["events"]))
        r = reviews["events"][key]
        r["assets"]["vid"].update(
            frames_checked=True, expression="합성", action="연습", skip_reason="무음"
        )
        r.update(privacy_safe=True, audio_checked=True)

        def rank():
            discovery.save(root / "notes.json", reviews)
            return intake.rank(batch, root / "notes.json")[0]

        self.assertEqual(rank()["held"], 1)
        r["story"] = card = idea("A", 8)
        for n, k in enumerate(story.MOMENTS):
            card[k].pop("beat")
            card[k].update(source="vid", at=0.2 + n)
        self.assertEqual(rank()["selected"][0]["score"], 80)
        for flag in ("privacy_safe", "audio_checked"):
            r[flag] = False
            self.assertFalse(rank()["selected"])
            r[flag] = True
        card["after"]["at"] = 10
        with self.assertRaises(ValueError):
            rank()
        card["after"]["at"] = 2.2
        rank()
        job = root / "intake"
        intake.scan(batch, root / "notes.json", paths, key, job)
        doc = discovery.read(job / "scan.json")
        self.assertTrue(doc["story_mode"])
        self.assertEqual(doc["intake"]["story"]["choice"]["source"], "S01")

    def test_review_to_render(self):
        root = self.root
        run = root / "run.json"
        workflow.init(run)
        workflow.record(run, "scan", "scan.json")
        sb.put(root / "brief.json", dict(self.p, recommend="B"))
        sb.export(root / "brief.json", root / "boards")
        workflow.record(run, "boards", "boards/review.json")
        self.assertEqual(sb.get(root / "boards/comparison.json")["leaders"], ["B", "C"])
        sb.choose(root / "boards/review.json", "A", root / "choice.json")
        workflow.record(run, "choose", "choice.json")
        sb.seed(root / "choice.json", root / "draft.json")
        workflow.record(run, "seed", "draft.json")
        p = sb.get(root / "draft.json")
        self.assertEqual(p["planning"]["story"], self.p["options"][0]["story"])
        self.assertFalse(p["clips"][-1]["cues"])
        self.assertLessEqual(p["clips"][1]["start"], 0.7)
        self.assertAlmostEqual(p["clips"][1]["cues"][0]["end"], 0.65)
        self.assertGreaterEqual(p["clips"][-1]["end"], 2.8)
        for case in ("trim", "caption", "change"):
            bad = copy.deepcopy(p)
            if case == "trim":
                bad["clips"][-1]["end"] = 2.4
            if case == "change":
                bad["planning"]["story"]["goal"] = "changed"
            if case == "caption":
                bad["clips"][-1]["cues"] = [
                    dict(id="extra", style="note", start=0, end=0.1, text="test")
                ]
            with self.assertRaises(ValueError):
                reel.validate(bad, root)
        base = root / "base.json"
        video = root / "preview.mp4"
        agent.save(root / "draft.json", base, p, None, [])
        workflow.record(run, "snapshot", "base.json")
        reel.render(p, root, video, 360, False)
        workflow.record(run, "render", "preview.mp4")
        qa = quality.template(base, video)
        self.assertEqual(
            qa["watch"]["after"]["output_seconds"], agent.timeline(p)[-1]["at"]
        )
        self.assertNotIn("종이", video.with_suffix(".srt").read_text())
        qa.update(
            decision="approve",
            editor="test",
            reviewer="test",
            scores=quality.LIMITS,
            evidence="Synthetic footage, 0 to 2 seconds",
        )
        review = root / "qa-in.json"
        for flag in [None, False, True]:
            qa["checks"] = dict.fromkeys(qa["checks"], True)
            qa["checks"]["visible_after"] = flag
            discovery.save(review, qa)
            result = quality.evaluate(base, video, review)
            self.assertEqual(result["passed"], flag is True, result)
        discovery.save(root / "qa.json", result)
        workflow.record(run, "qa", "qa.json")


if __name__ == "__main__":
    unittest.main()
