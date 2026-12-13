"""One relevant source + answer span per positive question."""

from time import perf_counter

from .prepare import ROOT
from .search import Retriever, read


def evaluate(retriever):
    ranks = []
    empty = []
    times = []
    for q in read(ROOT / "gold.jsonl"):
        t = perf_counter()
        rows = retriever.search(
            q["question"], q["country"], source_type="official", top_k=5
        )
        times.append((perf_counter() - t) * 1000)
        if q["expected"]:
            targets = [(q["expected"], q["contains"])]
            targets.extend(
                ([doc], span) for doc, span in q.get("alternative_evidence", {}).items()
            )
            rank = next(
                (
                    i
                    for i, row in enumerate(rows, 1)
                    if any(
                        row["document_id"] in ids
                        and span.casefold() in row["text"].casefold()
                        for ids, span in targets
                    )
                ),
                0,
            )
            ranks.append(rank)
            ok = rank > 0
        else:
            empty.append(not rows)
            ok = not rows
        if not ok:
            print(q["question"], [(r["id"], r["score"]) for r in rows])
    print(
        f"Recall@5 {sum(bool(r) for r in ranks)}/{len(ranks)}; MRR@5 {sum(1 / r for r in ranks if r) / len(ranks):.4f}; empty {sum(empty)}/{len(empty)}; mean {sum(times) / len(times):.2f} ms"
    )


if __name__ == "__main__":
    evaluate(Retriever())
