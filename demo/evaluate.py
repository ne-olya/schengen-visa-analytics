"""Replay the French text questions against the macOS demo, without UI automation."""
import json
from pathlib import Path
import subprocess

import france

ROOT = Path(__file__).resolve().parent
APP = ROOT / "build/Vizavi.app/Contents"
HTML = (APP / "Resources/vizavi-france-demo.html").read_text()
DATA = json.loads(HTML.split('id="demo-data">')[1].split('</script>')[0])


def javascript(expression, args):
    # Exercise the bundled router and output guard. Inputs are passed as JSON.
    router = HTML[HTML.index("const scope"):HTML.index("window.receiveSources")]
    guard = HTML[HTML.index("function needsSourceText"):HTML.index("window.showLocalAnswer =")]
    script = """
    const [data, args] = JSON.parse(require("fs").readFileSync(0, "utf8"));
    const city = {value: "Все города"};
    const format = new Intl.NumberFormat("ru");
    """ + router + guard + "\nconsole.log(JSON.stringify(" + expression + "));"
    result = subprocess.check_output(["node", "-e", script], text=True, input=json.dumps([DATA, args]))
    return json.loads(result)


def evaluate(question, route):
    if "missing" in route:
        return {"missing": route["missing"]}
    if "directAnswer" in route:
        return {"stats": route["directAnswer"]}
    if route["evidence"] == "__cases__":
        return {"cases": france.search_cases(question, route["city"], route["outcome"])}

    rows = json.loads(france.INDEX.read_text())
    ids = {row[2]: i for i, (row, _) in enumerate(rows, 1)}
    ranked = france.rank(question, rows)
    result = {"ranking": [ids[item[4]] for item in ranked[:5]]}
    sources = france.search(question, ranked=ranked)
    if not sources:
        return dict(result, missing="Нет подтверждения")
    source = sources[0]["text"]
    answer = subprocess.check_output(
        [str(APP / "MacOS/Vizavi"), "--ask", question, source], text=True, timeout=90
    ).strip()
    fallback = javascript("needsSourceText(...args)", [answer, source])
    return dict(result, source=source, raw=answer, answer=source if fallback else answer)


def main():
    files = ("eval/dataset/questions_mvp.jsonl", "retrieval/final.jsonl")
    items = []
    for path in files:
        with (ROOT.parent / path).open() as stream:
            items.extend(q for q in map(json.loads, stream) if q.get("country") == "Франция")
    routes = javascript("args.map(getContext)", [q["question"] for q in items])
    for q, route in zip(items, routes, strict=True):
        result = evaluate(q["question"], route)
        result.update(id=q["id"], question=q["question"], expected=q["expected_behavior"])
        print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
