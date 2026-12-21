"""Evidence-backed editorial comparisons. Ratings are observations, not forecasts."""

import math
import re

WEIGHTS = dict(
    context=15,
    question=15,
    goal=15,
    interaction=15,
    character=15,
    surprise=10,
    ending=10,
    series=5,
)
MOMENTS = ("choice", "response", "after")
CHECKS = ("clear_opening", "visible_choice", "honest_ending")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def template():
    return dict(
        context="",
        question="",
        goal="",
        choice=None,
        response=None,
        after=None,
        next="",
        ratings=dict.fromkeys(WEIGHTS),
    )


def score(ratings):
    require(
        isinstance(ratings, dict)
        and set(ratings) == set(WEIGHTS)
        and all(type(v) is int and 0 <= v <= 10 for v in ratings.values()),
        "story ratings require exactly eight integer values from 0 to 10",
    )
    points = {k: w * ratings[k] for k, w in WEIGHTS.items()}
    return dict(
        score=sum(points.values()) / 10, points={k: x / 10 for k, x in points.items()}
    )


def require_text(x, field):
    require(isinstance(x, str) and x.strip(), "missing story " + field)


def validate(card, *, sources=None, beats=None):
    """A scout cites source seconds. A board cites its existing ordered beat IDs."""
    require(
        isinstance(card, dict) and (sources is None) != (beats is None),
        "expected a story and one source of evidence",
    )
    require(set(card) == set(template()), "invalid story fields")
    for k in ("context", "question"):
        require_text(card[k], k)
    for k in ("goal", "next"):
        require(isinstance(card[k], str), "invalid story " + k)
    result = score(card["ratings"])
    for k, factor in (("goal", "goal"), ("next", "series")):
        require(
            card[k].strip() or not card["ratings"][factor], "score zero when no " + k
        )
    require(card["choice"] is not None, "missing story choice")
    require(
        card["response"] is not None or card["after"] is None, "after without response"
    )
    require(
        card["response"] is not None or not card["ratings"]["interaction"],
        "score interaction zero without response",
    )
    last, position = {}, -1
    for k in MOMENTS:
        ev = card[k]
        if ev is None:
            continue
        require(isinstance(ev, dict), "invalid story " + k)
        require_text(ev.get("observed"), k + ".observed")
        if beats is not None:
            require(
                set(ev) == {"beat", "observed"}
                and isinstance(ev["beat"], str)
                and ev["beat"] in beats,
                "unknown story beat " + k,
            )
            i = list(beats).index(ev["beat"])
            require(i > position, "story beats must follow choice, response, after")
            position = i
            shot = beats[ev["beat"]]
            source, at = shot["source"], shot["at"]
        else:
            require(set(ev) == {"source", "at", "observed"}, "invalid story evidence")
            source, at = ev["source"], ev["at"]
            require(
                isinstance(source, str) and source in sources, "unknown story source"
            )
            media = sources[source]
            require(
                type(at) in (int, float)
                and math.isfinite(at)
                and (
                    at == 0 if media["kind"] == "image" else 0 <= at < media["duration"]
                ),
                "story evidence outside media",
            )
        require(at > last.get(source, -1), "story evidence out of source order")
        last[source] = at
    return result


def beat_ids(option):
    ids = [
        b.get("id", f"{option['id']}{i:02}") for i, b in enumerate(option["beats"], 1)
    ]
    require(
        all(isinstance(k, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", k) for k in ids)
        and len(ids) == len(set(ids)),
        "invalid or duplicate beat id",
    )
    return ids


def compare(options):
    # Do not use a default zero for an unrated option. Never change the chosen edit.
    require([o["id"] for o in options] == list("ABC"), "compare A, B and C")
    rows = []
    for o in options:
        beats = dict(zip(beat_ids(o), o["beats"], strict=True))
        card = o.get("story")
        rating = validate(card, beats=beats)
        rows.append(dict(id=o["id"], question=card["question"], **rating))
    require(
        len({" ".join(r["question"].split()) for r in rows}) == 3,
        "vary the viewer question",
    )
    ranking = sorted(rows, key=lambda r: -r["score"])
    return dict(
        ranking=ranking,
        leaders=[r["id"] for r in ranking if r["score"] == ranking[0]["score"]],
    )


def checks(card):
    if not card:
        return ()
    return CHECKS + tuple("visible_" + k for k in ("response", "after") if card[k])


def validate_beat(b, media):
    visual = b.get("visual_only", False)
    require(
        type(visual) is bool and not (visual and (b.get("copy") or b.get("quote"))),
        "visual_only cannot also supply a caption or dialogue",
    )
    if "keep" in b:
        span = b["keep"]
        require(
            media["kind"] == "video"
            and isinstance(span, list)
            and len(span) == 2
            and all(type(x) in (int, float) and math.isfinite(x) for x in span)
            and 0 <= span[0] <= b["at"] < span[1] <= media["duration"],
            "keep must be a source interval containing the beat",
        )
