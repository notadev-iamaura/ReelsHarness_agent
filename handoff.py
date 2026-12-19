"""Private role receipts. No role invocation, media transfer or publishing."""

import argparse
import json
from pathlib import Path

from reel import check, digest, sha


def contract(inputs, outputs, done):
    return dict(inputs=inputs.split(), outputs=outputs.split(), done=done)


CONTRACTS = {
    "orchestrator": contract("request", "plan", "범위와 사용자가 승인한 방향 기록"),
    "scout": contract("inventory", "brief", "원본과 대사 검토 상태 기록"),
    "editor": contract(
        "brief", "checkpoint video report", "검증한 편집표와 렌더 결과 연결"
    ),
    "reviewer": contract(
        "checkpoint video report", "qa", "완성본을 재생하고 기술 및 내용 검수 통과"
    ),
    "growth": contract(
        "context", "copy", "확인한 장면과 요청한 플랫폼에 맞는 문안 작성"
    ),
    "analyst": contract("metrics", "analysis", "관찰과 가설, 후속 실험 구분"),
    "file_manager": contract("inventory", "manifest", "지정한 파일의 이름과 해시 대조"),
}


def artifact(root, path):
    path = path.resolve(strict=True)
    rel = path.relative_to(root)
    check(path.is_file(), "expected regular file")
    return dict(path=str(rel), sha256=sha(path))


def build(root, role, actor, inputs, outputs):
    check(isinstance(actor, str) and actor.strip(), "actor required")
    spec = CONTRACTS[role]
    row = dict(schema=1, role=role, actor=actor.strip(), done=spec["done"])
    for label, group in (("inputs", inputs), ("outputs", outputs)):
        check(set(group) == set(spec[label]), f"expected {label}: {spec[label]}")
        row[label] = {k: artifact(root, p) for k, p in group.items()}
    paths = [
        v["path"] for group in (row["inputs"], row["outputs"]) for v in group.values()
    ]
    check(len(paths) == len(set(paths)), "handoff requires distinct artifacts")
    if role in ("editor", "reviewer"):
        media = outputs if role == "editor" else inputs
        checkpoint, report = media["checkpoint"], media["report"]
        fields = json.loads(report.read_text(encoding="utf8"))
        project = digest(json.loads(checkpoint.read_text(encoding="utf8")))
        group = row["outputs"] if role == "editor" else row["inputs"]
        video_id = group["video"]["sha256"]
        check(
            fields["sha256"] == video_id
            and fields["project"] == project
            and fields["clean"] is False,
            "mismatched render artifacts",
        )
        if role == "reviewer":
            qa = json.loads(outputs["qa"].read_text(encoding="utf8"))
            check(
                qa["passed"] is True
                and qa["technical"]["passed"] is True
                and qa["content"]["passed"] is True
                and qa["project"] == project
                and qa["sha256"] == video_id
                and qa["content"]["reviewer"].strip() == row["actor"]
                and qa["technical"]["report_sha256"] == digest(fields),
                "QA not approved for this render",
            )
    return dict(**row, id=digest(row))


def verify(path):
    row = json.loads(path.read_text(encoding="utf8"))
    root = path.resolve().parent
    args = [
        {k: root / v["path"] for k, v in row[key].items()}
        for key in ("inputs", "outputs")
    ]
    check(row == build(root, row["role"], row["actor"], *args), "changed handoff")
    return row


def paths(pairs):
    values = {}
    for pair in pairs:
        key, eq, name = pair.partition("=")
        check(eq and name and key not in values, "use unique key=path pairs")
        values[key] = Path(name)
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="operation", required=True)
    cmds.add_parser("spec").add_argument("role", nargs="?", choices=CONTRACTS)
    create = cmds.add_parser("create")
    create.add_argument("role", choices=CONTRACTS)
    create.add_argument("--actor", required=True)
    create.add_argument("--input", action="append", required=True)
    create.add_argument("--output", action="append", required=True)
    create.add_argument("--out", type=Path, required=True)
    cmds.add_parser("verify").add_argument("ticket", type=Path)
    args = parser.parse_args()
    if args.operation == "spec":
        return CONTRACTS[args.role] if args.role else CONTRACTS
    if args.operation == "verify":
        return verify(args.ticket)
    row = build(
        args.out.resolve().parent,
        args.role,
        args.actor,
        paths(args.input),
        paths(args.output),
    )
    with args.out.open("x", encoding="utf8") as f:
        json.dump(row, f, ensure_ascii=False, indent=2)
    return row


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, AttributeError, TypeError) as exc:
        raise SystemExit(str(exc))
