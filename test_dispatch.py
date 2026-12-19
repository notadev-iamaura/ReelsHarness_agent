"""Synthetic host execution records; no real subagent or network calls."""

import json
import subprocess
import sys
import tempfile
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


class BudgetPolicy(unittest.TestCase):
    def setUp(self):
        self.default = agent_models.profile("growth")
        self.choice = dict(model="other-approved", reasoning_effort="medium")
        self.policy = dict(
            cost_unit="credits",
            min_samples=3,
            allowed=dict(growth=[self.default, self.choice]),
            samples=[],
        )
        for cfg, cost in ((self.default, 5), (self.choice, 3)):
            for i in range(3):
                self.policy["samples"].append(
                    dict(
                        **cfg,
                        task="copy",
                        role="growth",
                        risk="normal",
                        execution=f"{cfg['model']}-{i}",
                        cost=cost,
                        success=True,
                        quality=91,
                    )
                )

    def select(self):
        return dispatch.optimize(self.policy, "copy", "growth", "normal", self.default)

    def test_measured_choice(self):
        row = self.select()
        self.assertEqual(dispatch.pair(row), dispatch.pair(self.choice))
        self.assertEqual(row["selection"]["reason"], "lower_observed_cost")
        self.assertEqual(row["selection"]["observed"][1]["mean_cost"], 3)
        self.policy["samples"][0]["cost"] = None
        self.assertEqual(self.select()["selection"]["reason"], "insufficient_baseline")

    def test_safeguards(self):
        final = self.policy["samples"][-1]
        for change in [
            dict(task="new"),
            dict(role="analyst"),
            dict(risk="high"),
            dict(success=False),
            dict(cost=None),
            dict(quality=90),
            dict(cost=30),
            dict(model="not-allowed"),
            dict(reasoning_effort="low"),
        ]:
            self.policy["samples"][-1] = dict(final, **change)
            self.assertEqual(dispatch.pair(self.select()), dispatch.pair(self.default))
        self.policy["samples"][-1] = final
        for row in self.policy["samples"]:
            row["risk"] = "high"
        high = dispatch.optimize(self.policy, "copy", "growth", "high", self.default)
        self.assertEqual(high["selection"]["reason"], "high_risk_default")
        self.policy["allowed"]["growth"] = [self.choice]
        with self.assertRaisesRegex(ValueError, "not permitted"):
            self.select()

    def test_invalid_observations(self):
        final = self.policy["samples"][-1]
        for change in [
            dict(cost_unit="USD"),
            dict(cost=-1),
            dict(cost=float("nan")),
            dict(quality=101),
            dict(execution=self.policy["samples"][0]["execution"]),
            dict(success=1),
        ]:
            self.policy["samples"][-1] = dict(final, **change)
            with self.assertRaises(ValueError):
                self.select()

    def test_policy_cli_and_pinning(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            fn = root / "policy.json"
            fn.write_text(json.dumps(self.policy))
            with self.assertRaisesRegex(ValueError, "delegation"):
                dispatch.route("copy", "normal", False, policy_path=fn)
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    Path(__file__).with_name("dispatch.py"),
                    "plan",
                    "copy",
                    "--delegate",
                    "--policy",
                    "policy.json",
                    "--out",
                    "plan.json",
                ],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
            )
            path = root / "plan.json"
            self.assertEqual(
                dispatch.progress(path, {})["next"]["model"], self.choice["model"]
            )
            self.policy["samples"][0]["execution"] = "new-run"
            fn.write_text(json.dumps(self.policy))
            with self.assertRaisesRegex(ValueError, "plan or role"):
                dispatch.load_plan(path)


if __name__ == "__main__":
    unittest.main()
