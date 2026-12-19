"""Route work for the host, then check its recorded executions and role receipts."""

import argparse
import json
import uuid
from pathlib import Path

import agent_models
import handoff
from reel import check, digest

TASKS = {
    "new": ("scout", "editor", "reviewer"),
    "direct": ("editor", "reviewer"),
    "revision": ("editor", "reviewer"),
    "discovery": ("scout",),
    "planning": ("scout",),
    "copy": ("growth",),
    "analysis": ("analyst",),
    "files": ("file_manager",),
}


def route(task, risk, delegate, plan_id=None):
    check(risk in ("normal", "high") and type(delegate) is bool, "bad routing options")
    roles = TASKS[task]
    if risk == "high" and task in ("direct", "revision"):
        roles = ("scout",) + roles
    steps = []
    for role in roles:
        spec = handoff.CONTRACTS[role]
        instructions = spec["done"]
        if role == "scout" and task in ("direct", "revision"):
            instructions = "승인된 방향을 유지하고 원본의 가림·발화 위험만 확인"
        if role == "editor" and task == "new":
            instructions += ". 사용자가 선택했거나 선택을 위임한 경우에만 제작"
        if role == "reviewer":
            instructions += ". 실제 영상을 재생해 대사·화자·개인정보·가림·싱크를 대조"
            if delegate:
                instructions += (
                    ". 편집자와 다른 실행자가 quality.py check --independent로 검증"
                )
            if task == "revision":
                instructions += ". agent.py verify로 요청 외 변경도 검사"
        steps.append(
            dict(
                role=role,
                mode="delegate" if delegate else "host",
                **agent_models.profile(role if delegate else "orchestrator"),
                instructions=instructions,
                inputs=spec["inputs"],
                outputs=spec["outputs"],
            )
        )
    plan = dict(
        schema=1,
        task=task,
        risk=risk,
        delegate=delegate,
        run=plan_id or uuid.uuid4().hex,
        steps=steps,
        independent=delegate and "reviewer" in roles,
    )
    return dict(**plan, id=digest(plan))


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def load_plan(path):
    p = read(path)
    check(
        p == route(p["task"], p["risk"], p["delegate"], p["run"]),
        "plan or role configuration changed",
    )
    return p


def execution(plan, root, role, ticket, actor, run_id):
    check(ticket.resolve().parent == root, "ticket must be beside plan")
    row = handoff.verify(ticket)
    check(
        role in [s["role"] for s in plan["steps"]]
        and row["role"] == role
        and row["actor"] == actor.strip()
        and run_id.strip(),
        "unexpected role or actor",
    )
    return dict(
        plan=plan["id"],
        role=role,
        actor=actor.strip(),
        execution=run_id.strip(),
        ticket=ticket.name,
        ticket_id=row["id"],
        status="completed",
    )


def progress(plan_path, receipts, require_done=False):
    root = plan_path.resolve().parent
    p = load_plan(plan_path)
    roles = [s["role"] for s in p["steps"]]
    check(
        list(receipts) == roles[: len(receipts)], "unexpected role or execution order"
    )
    confirmed = {}
    tickets = {}
    for role, path in receipts.items():
        check(path.resolve().parent == root, "receipt must be beside plan")
        item = read(path)
        ticket = root / item["ticket"]
        check(
            item == execution(p, root, role, ticket, item["actor"], item["execution"]),
            "failed or changed execution receipt",
        )
        row = tickets[role] = handoff.verify(ticket)
        if role == "reviewer":
            editor = confirmed["editor"]
            check(
                tickets["editor"]["outputs"] == row["inputs"],
                "reviewed a different edit",
            )
            qa = read(root / row["outputs"]["qa"]["path"])["content"]
            check(
                qa["editor"].strip() == editor["actor"],
                "review references a different editor",
            )
            if p["independent"]:
                check(
                    qa["independent"] is True
                    and item["actor"] != editor["actor"]
                    and item["execution"] != editor["execution"],
                    "independent run required",
                )
        confirmed[role] = item
    done = len(confirmed) == len(roles)
    check(done or not require_done, "missing execution receipts")
    step = None if done else p["steps"][len(confirmed)].copy()
    if step and step["role"] == "reviewer":
        step["artifacts"] = tickets["editor"]["outputs"]
        step["editor"] = confirmed["editor"]["actor"]
    elif step and step["role"] == "editor" and "scout" in tickets:
        step["context"] = tickets["scout"]["outputs"]
    return dict(
        plan=p["id"],
        verified=done,
        independent_verified=done and p["independent"],
        receipts=confirmed,
        next=step,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("task", choices=TASKS)
    plan.add_argument("--risk", choices=["normal", "high"], default="normal")
    plan.add_argument("--delegate", action="store_true")
    plan.add_argument("--out", type=Path, required=True)
    receipt = sub.add_parser("receipt")
    receipt.add_argument("plan", type=Path)
    receipt.add_argument("role", choices=handoff.CONTRACTS)
    receipt.add_argument("--ticket", type=Path, required=True)
    receipt.add_argument("--actor", required=True)
    receipt.add_argument("--run", required=True)
    receipt.add_argument("--out", type=Path, required=True)
    for name in ("next", "verify"):
        cmd = sub.add_parser(name)
        cmd.add_argument("plan", type=Path)
        cmd.add_argument("--receipt", action="append", default=[])
    args = parser.parse_args()
    if args.cmd == "plan":
        result = route(args.task, args.risk, args.delegate)
    elif args.cmd == "receipt":
        root = args.plan.resolve().parent
        check(args.out.resolve().parent == root, "receipt must be beside plan")
        result = execution(
            load_plan(args.plan), root, args.role, args.ticket, args.actor, args.run
        )
    else:
        return progress(args.plan, handoff.paths(args.receipt), args.cmd == "verify")
    with args.out.open("x", encoding="utf8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, AttributeError, TypeError) as exc:
        raise SystemExit(str(exc))
