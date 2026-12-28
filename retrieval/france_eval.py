"""Evaluate the frozen French demo through its own router and rankers."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from statistics import mean
from time import perf_counter
from unittest.mock import patch
from urllib.request import Request, urlopen

from demo import france

from .benchmark import questions


def snapshot():
    html = (france.ROOT / "vizavi-france-demo.html").read_text(encoding="utf8")
    data = json.loads(html.split('id="demo-data">')[1].split("</script>")[0])
    docs = [(q["source"], q["answer"]) for q in data["questions"]]
    docs.extend((url, body) for url, _, body in france.EXTRA)
    return html, data, docs


def routes(items):
    html, data, _ = snapshot()
    script = (
        """
    const [data, qs] = JSON.parse(require("fs").readFileSync(0, "utf8"));
    const city = {value: "Все города"}, format = new Intl.NumberFormat("ru");
    """
        + html[html.index("const scope") : html.index("window.receiveSources")]
        + """
    console.log(JSON.stringify(qs.map(getContext)));
    """
    )
    payload = json.dumps([data, [q["question"] for q in items]])
    return json.loads(subprocess.check_output(["node", "-e", script], input=payload.encode()))


def metrics(gold, ranking):
    if not gold:
        return {}
    if len(set(ranking)) != len(ranking):
        raise ValueError("Duplicate ranked IDs")
    hits = [i for i, k in enumerate(ranking, 1) if k in gold]
    n = sum(i <= 5 for i in hits)
    first = hits[0] if hits else None
    rr = 1 / first if first else 0
    return dict(
        hits=n,
        first=first,
        recall=n / len(set(gold)),
        rr5=rr if n else 0,
        rr=rr,
        hit=int(n > 0),
        precision=n / 5,
    )


def server_encode(lines):
    body = json.dumps(dict(input=lines)).encode()
    req = Request(
        "http://127.0.0.1:8080/v1/embeddings",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=90) as response:
        vectors = [
            r["embedding"] for r in sorted(json.load(response)["data"], key=lambda x: x["index"])
        ]
    if len(vectors) != len(lines) or any(len(v) != 1536 for v in vectors):
        raise ValueError("Unexpected Qwen embeddings")
    return vectors


def evaluate(q, route, rows, ids):
    query = q["question"]
    ranking = []
    sent = []
    original = france.rank

    def capture(*args):
        ranked = original(*args)
        ranking.extend(r[3] for r in ranked)
        return ranked

    start = perf_counter()
    if route.get("evidence") == "__cases__":
        with patch.object(france, "rank", capture):
            cases = france.search_cases(query, route["city"], route["outcome"], archive_only=True)
        sent = [c["case_id"] for c in cases]
    elif route.get("evidence") == "__retrieve__":
        ranked = original(query, rows)
        ranking = [ids[r[4]] for r in ranked]
        sent = [ids[r["text"]] for r in france.search(query, ranked=ranked)]
    elapsed = (perf_counter() - start) * 1000
    refused = "missing" in route or ("evidence" in route and not sent)
    # Different corpora can share numeric IDs. A wrong route cannot earn credit.
    wrong_route = bool(route.get("evidence")) and (
        (route["evidence"] == "__cases__") != (q["source_type"] == "telegram")
    )
    return dict(
        **q,
        route=route,
        top5=ranking[:5],
        sent=sent,
        wrong_route=wrong_route,
        refused=refused,
        candidates=len(ranking),
        ms=elapsed,
        **metrics(q["expected"], [] if wrong_route else ranking),
    )


def summary(results):
    pos = [r for r in results if r["answer"]]
    neg = [r for r in results if not r["answer"]]
    return dict(
        positive=len(pos),
        negative=len(neg),
        abstention=mean(r["refused"] for r in neg),
        supported=mean(
            not r.get("wrong_route") and bool(set(r["sent"]) & set(r["expected"])) for r in pos
        ),
        **{k: mean(r[k] for r in pos) for k in ("recall", "rr5", "rr", "hit", "precision", "ms")},
    )


def run(split="france"):
    items = questions(split)
    contexts = routes(items)
    _, _, docs = snapshot()
    ids = {body: i for i, (_, body) in enumerate(docs, 1)}
    france.build()
    rows = json.loads(france.INDEX.read_text(encoding="utf8"))
    france.case_rows(archive_only=True)
    results = [evaluate(q, r, rows, ids) for q, r in zip(items, contexts, strict=True)]
    direct = []
    for r in results:
        if not r["answer"]:
            continue
        if "evidence" in r["route"]:
            continue
        q = next(q for q in items if q["id"] == r["id"])
        route = {"evidence": "__retrieve__"}
        if q["source_type"] == "telegram":
            route = routes([{"question": "Покажите примеры: " + q["question"]}])[0]
        direct.append(evaluate(q, route, rows, ids))
    return dict(
        bypass=direct,
        results=results,
        summary={
            kind: summary([r for r in results if r["source_type"] == kind])
            for kind in ("official", "telegram")
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", action="store_true")
    parser.add_argument(
        "--split",
        choices=("france", "france_holdout", "france_control", "france_validation"),
        default="france",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        runtime = Path(tmp)
        # Keep the original CLI model directory while isolating the case cache.
        encode = france.encode

        def cli(lines):
            with patch.object(france, "RUNTIME", france.ROOT / "runtime"):
                return encode(lines)

        with (
            patch.object(france, "RUNTIME", runtime),
            patch.object(france, "INDEX", runtime / "france.json"),
            patch.object(france, "encode", server_encode if args.server else cli),
        ):
            print(json.dumps(run(args.split), ensure_ascii=False, indent=2))
