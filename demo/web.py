"""Serve only the French demo and its question endpoint on loopback."""
import asyncio
import json
from datetime import date
from statistics import median
from functools import lru_cache
from pathlib import Path
import subprocess
import socket
import webbrowser
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

try:
    from . import france
    from .quality import panel, REPORTS
except ImportError:
    import france
    from quality import panel, REPORTS

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "build/Vizavi.app/Contents/MacOS/Vizavi"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
inference = asyncio.Lock()


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f]+$")
    kind: Literal["cases", "official"]
    city: str = Field(default="Все города", min_length=1, max_length=80)
    outcome: Literal["", "approved", "refused"] = ""


def generation_model():
    return subprocess.check_output([str(MODEL), "--model-name"], text=True, timeout=5).strip()


@app.get("/", response_class=HTMLResponse)
def home():
    html = (ROOT / "vizavi-france-demo.html").read_text()
    snapshot = ROOT / "data/cases-december.jsonl"
    if snapshot.exists():
        prefix, rest = html.split('id="demo-data">', 1)
        raw, suffix = rest.split('</script>', 1)
        data = json.loads(raw)
        data["cards"] = [json.loads(line) for line in snapshot.read_text().splitlines() if line.strip()]
        for card in data["cards"]:
            data["stats"].setdefault(card["filing_city"] or "Не указан", {})
        for city in data["stats"]:
            cards = [c for c in data["cards"] if city == "Все города" or (c["filing_city"] or "Не указан") == city]
            days = []
            for card in cards:
                starts = {e["date"] for e in card["events"] if e["type"] == "submitted" and e["date"]}
                ends = {e["date"] for e in card["events"] if e["type"] in ("approved", "refused", "passport_ready") and e["date"]}
                if len(starts) == len(ends) == 1:
                    duration = (date.fromisoformat(next(iter(ends))) - date.fromisoformat(next(iter(starts)))).days
                    if duration >= 0:
                        days.append(duration)
            data["stats"][city] = dict(cases=len(cards), approved=sum(c["outcome"] == "approved" for c in cards),
                refused=sum(c["outcome"] == "refused" for c in cards), dated=len(days), median=median(days) if days else None)
        html = prefix + 'id="demo-data">' + json.dumps(data, ensure_ascii=False).replace("<", "\\u003c") + '</script>' + suffix
        html = html.replace("Архив 12.11–12.12.2026", "Снимок обработки 28.12.2026 · Франция · возможны ошибки извлечения")
    name = generation_model()
    html = html.replace('</main>', panel() + '</main>')
    return HTMLResponse(html.replace("Локальная Qwen · веб-версия", name + " · веб-версия"), headers={
        "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"
    })


@app.get("/quality/{report}", response_class=PlainTextResponse)
def quality_report(report: str):
    if report not in REPORTS:
        raise HTTPException(404, "Отчёт не найден")
    return PlainTextResponse(REPORTS[report].read_text(), headers={"Cache-Control": "no-store"})


@app.get("/health")
def health():
    return {"status": "ok", "model": generation_model(),
            "snapshot": "december" if (ROOT / "data/cases-december.jsonl").exists() else "archive"}


@lru_cache(maxsize=32)
def official(question, model_name):
    rows = france.search(question)
    if not rows:
        return {"rows": []}
    source = rows[0]["text"]
    try:
        answer = subprocess.check_output(
            [str(MODEL), "--ask", question, source], timeout=55, text=True
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return {"rows": rows, "answer": source, "fallback": True}
    return {"rows": rows, "answer": answer}


@app.post("/api/ask")
async def ask(query: Query):
    if inference.locked():
        raise HTTPException(429, "Модель занята. Повторите вопрос через несколько секунд.")
    async with inference:
        if query.kind == "cases":
            rows = await asyncio.to_thread(france.search_cases, query.question, query.city, query.outcome,
                                           archive_only=False)
            return {"rows": rows}
        name = await asyncio.to_thread(generation_model)
        return await asyncio.to_thread(official, query.question, name)


if __name__ == "__main__":
    import uvicorn
    config = uvicorn.Config(app, access_log=False, proxy_headers=False)
    server = uvicorn.Server(config)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", 8000))
        except OSError as error:
            raise SystemExit(f"Не удалось открыть локальный порт 8000. {error}")
        listener.listen()
        print("Визави · http://127.0.0.1:8000 · для остановки нажмите Ctrl+C", flush=True)
        url = "http://127.0.0.1:8000"
        if subprocess.run(["/usr/bin/open", "-a", "Google Chrome", url]).returncode:
            webbrowser.open(url)
        server.run(sockets=[listener])
