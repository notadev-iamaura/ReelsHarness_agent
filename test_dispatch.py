"""Synthetic host execution records; no real subagent or network calls."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

import agent_models
import dispatch
import handoff
import quality
import test_quality


class Routing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = cls.f = test_quality.QualityTest
        fixture.setUpClass()
        cls.addClassCleanup(fixture.doClassCleanups)
        cls.root = root = fixture.root
        fixture.qa.write_text(
            json.dumps(
                quality.evaluate(fixture.base, fixture.video, fixture.review, True)
            )
        )
        cls.plan = root / "dispatch.json"
        cls.plan.write_text(json.dumps(dispatch.route("direct", "normal", True)))
        cls.paths = {}
        for role, actor, inputs, outputs in [
            ("editor", "editor-test", dict(brief=root / "raw.json"), fixture.assets),
            ("reviewer", "reviewer-test", fixture.assets, dict(qa=fixture.qa)),
        ]:
            ticket = root / f"{role}.ticket.json"
            ticket.write_text(
                json.dumps(handoff.build(root, role, actor, inputs, outputs))
            )
            execution = dispatch.execution(
                dispatch.load_plan(cls.plan), root, role, ticket, actor, "run-" + role
            )
            receipt = cls.paths[role] = root / f"{role}.receipt.json"
            receipt.write_text(json.dumps(execution))

    def test_task_modes(self):
        for task in dispatch.TASKS:
            host = dispatch.route(task, "normal", False)
            self.assertTrue(all(x["mode"] == "host" for x in host["steps"]))
            self.assertFalse(host["independent"])
        high = dispatch.route("revision", "high", True)
        self.assertEqual(
            [x["role"] for x in high["steps"]], ["scout", "editor", "reviewer"]
        )
        self.assertEqual(
            high["steps"][1]["model"], agent_models.profile("editor")["model"]
        )
        self.assertEqual(
            dispatch.route("copy", "normal", True)["steps"][0]["role"], "growth"
        )

    def test_review_routing(self):
        self.assertFalse(dispatch.progress(self.plan, {})["verified"])
        after = dispatch.progress(self.plan, {"editor": self.paths["editor"]})
        self.assertEqual(after["next"]["editor"], "editor-test")
        self.assertEqual(after["next"]["role"], "reviewer")
        self.assertEqual(
            after["next"]["artifacts"]["video"]["sha256"], self.f.ids["sha256"]
        )
        final = dispatch.progress(self.plan, self.paths, True)
        self.assertTrue(final["independent_verified"])
        self.assertIsNone(final["next"])

    def test_blockers(self):
        with self.assertRaisesRegex(ValueError, "missing execution"):
            dispatch.progress(self.plan, {}, True)
        with self.assertRaisesRegex(ValueError, "unexpected role"):
            dispatch.progress(self.plan, {"reviewer": self.paths["reviewer"]})
        copy = self.root / "bad.json"
        for change in [
            dict(actor="editor-test"),
            dict(execution="run-editor"),
            dict(status="failed"),
            dict(plan="another"),
            dict(ticket_id="different"),
        ]:
            copy.write_text(
                json.dumps(dict(dispatch.read(self.paths["reviewer"]), **change))
            )
            with self.assertRaises(ValueError):
                dispatch.progress(self.plan, dict(self.paths, reviewer=copy), True)

    def test_cli(self):
        def run(*args):
            p = subprocess.run(
                [sys.executable, "-B", Path(__file__).with_name("dispatch.py"), *args],
                cwd=self.root,
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(p.stdout)

        plan = run("plan", "direct", "--delegate", "--out", "cli.json")
        self.assertTrue(plan["independent"])
        run(
            "receipt",
            "cli.json",
            "editor",
            "--actor",
            "editor-test",
            "--run",
            "123",
            "--ticket",
            "editor.ticket.json",
            "--out",
            "e.json",
        )
        res = run("next", "cli.json", "--receipt", "editor=e.json")
        self.assertEqual(res["next"]["role"], "reviewer")
        run(
            "receipt",
            "cli.json",
            "reviewer",
            "--actor",
            "reviewer-test",
            "--run",
            "456",
            "--ticket",
            "reviewer.ticket.json",
            "--out",
            "r.json",
        )
        result = run(
            "verify",
            "cli.json",
            "--receipt",
            "editor=e.json",
            "--receipt",
            "reviewer=r.json",
        )
        self.assertTrue(result["verified"])


if __name__ == "__main__":
    unittest.main()
