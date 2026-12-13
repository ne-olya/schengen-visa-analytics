"""Ablations on the old, disclosed sets only. Never read the final set."""

import numpy as np
from rank_bm25 import BM25Okapi

from .benchmark import questions, relevant
from .encoders import e5, passages, section_rows
from .evidence import reciprocal
from .search import DATA, country_name, read, tokens


def test_variant(rows, qs, vecs, query_vecs, mode):
    words = [tokens(row["text"]) for row in rows]
    bm = BM25Okapi(words)
    ranks = []
    for q, vector in zip(qs, query_vecs, strict=True):
        if not q["expected"]:
            continue
        selected = [
            i
            for i, r in enumerate(rows)
            if r["country"] in (country_name(q["country"]), "EU")
        ]
        dense = vecs[selected] @ vector
        lex = bm.get_scores(sorted(set(tokens(q["question"]))))[selected]
        scores = reciprocal(dense, lex) if mode == "rrf" else dense
        order = np.argsort(-scores, kind="stable")[:5]
        ranks.append(
            next(
                (i for i, j in enumerate(order, 1) if relevant(q, rows[selected[j]])), 0
            )
        )
    return sum(bool(k) for k in ranks), round(
        sum(1 / k for k in ranks if k) / len(ranks), 4
    )


def run():
    from .search import mini as mini_model

    rows = read(DATA / "chunks.jsonl")
    dev = questions("dev")
    qs = dev + questions("test")
    mini = mini_model(False)
    query_vecs = np.array([next(e5().embed([q["question"]], query=True)) for q in qs])
    for mode in ("mini", "plain", "title", "overlap", "sections", "rrf"):
        group = (
            list(section_rows(read(DATA / "documents.jsonl")))
            if mode == "sections"
            else rows
        )
        queries = query_vecs
        if mode == "mini":
            with np.load(DATA / "index.npz") as index:
                if "MiniLM" not in str(index["model"]):
                    vecs = np.array(list(mini.embed([r["text"] for r in rows])))
                else:
                    vecs = index["vectors"]
            queries = np.array([next(mini.embed([q["question"]])) for q in qs])
        else:
            if mode != "rrf":
                vecs = np.array(list(e5().embed(list(passages(group, mode)))))
                if mode == "plain":
                    plain = vecs
            else:
                vecs = plain
        vecs = vecs / np.linalg.norm(vecs, axis=1, keepdims=True)
        queries = queries / np.linalg.norm(queries, axis=1, keepdims=True)
        for split, part in (
            ("dev", slice(None, len(dev))),
            ("diagnostic", slice(len(dev), None)),
        ):
            print(
                split,
                mode,
                len(group),
                test_variant(group, qs[part], vecs, queries[part], mode),
            )


if __name__ == "__main__":
    run()
