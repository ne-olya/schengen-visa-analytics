"""Local embeddings and optional contextual input. Evidence text remains verbatim."""

import re
import textwrap
from functools import lru_cache

import numpy as np

from .prepare import DATA

E5 = "Xenova/multilingual-e5-small"
REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"


class E5Encoder:
    def __init__(self, offline):
        from pathlib import Path

        import onnxruntime as ort
        from huggingface_hub import snapshot_download
        from tokenizers import Tokenizer

        folder = Path(
            snapshot_download(
                E5,
                revision=REVISION,
                cache_dir=str(DATA.parent / "models"),
                local_files_only=offline,
                allow_patterns=["tokenizer.json", "onnx/model_quantized.onnx"],
            )
        )
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        self.tokenizer.enable_truncation(max_length=512)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(
            str(folder / "onnx/model_quantized.onnx"),
            options,
            providers=["CPUExecutionProvider"],
        )

    def embed(self, texts, *, query=False):
        prefix = "query: " if query else "passage: "
        for start in range(0, len(texts), 8):
            batch = self.tokenizer.encode_batch(
                [prefix + t for t in texts[start : start + 8]]
            )
            ids = np.array([b.ids for b in batch], dtype=np.int64)
            mask = np.array([b.attention_mask for b in batch], dtype=np.int64)
            out = self.session.run(
                None,
                {
                    "input_ids": ids,
                    "attention_mask": mask,
                    "token_type_ids": np.zeros_like(ids),
                },
            )[0]
            pooled = (out * mask[:, :, None]).sum(1) / mask.sum(1, keepdims=True)
            yield from (
                pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9)
            ).astype(np.float32)


@lru_cache(maxsize=2)
def e5(offline=True):
    return E5Encoder(offline)


def passages(rows, mode="plain"):
    for i, row in enumerate(rows):
        text = row["text"]
        if mode == "title":
            text = row["title"] + " — " + row["category"] + "\n" + text
        if mode == "overlap":
            if i and rows[i - 1]["document_id"] == row["document_id"]:
                text = rows[i - 1]["text"][-85:] + " " + text
            if i + 1 < len(rows) and rows[i + 1]["document_id"] == row["document_id"]:
                text += " " + rows[i + 1]["text"][:85]
        yield text


def section_rows(documents):
    """Split at questions, articles and list markers. Keep tables together."""
    for doc in documents:
        buf = ""
        blocks = []
        if doc["id"] in {"eu-passports", "it-directive"}:
            blocks = [doc["text"]]
        else:
            for line in doc["text"].splitlines():
                start = line.endswith("?") or re.match(
                    r"^(?:Article |\d+[.)] |[-•] )", line
                )
                if buf and (start or len(buf) + len(line) > 560):
                    blocks.append(buf)
                    buf = ""
                buf = (buf + " " + line).strip()
            if buf:
                blocks.append(buf)
            blocks = [s for b in blocks for s in textwrap.wrap(b, 560)]
        for i, text in enumerate(blocks):
            yield dict(doc, id=f"{doc['id']}:s{i}", document_id=doc["id"], text=text)
