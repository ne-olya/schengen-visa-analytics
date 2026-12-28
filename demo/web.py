"""Serve only the French demo and its question endpoint on loopback."""
import asyncio
from functools import lru_cache
from pathlib import Path
import subprocess
import socket
import webbrowser
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

import france

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "build/Vizavi.app/Contents/MacOS/Vizavi"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
inference = asyncio.Lock()


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f]+$")
    kind: Literal["cases", "official"]
    city: Literal["Все города", "Москва", "Санкт-Петербург", "Регионы", "Не указан"] = "Все города"
    outcome: Literal["", "approved", "refused"] = ""


def generation_model():
    return subprocess.check_output([str(MODEL), "--model-name"], text=True, timeout=5).strip()


@app.get("/", response_class=HTMLResponse)
def home():
    html = (ROOT / "vizavi-france-demo.html").read_text()
    name = generation_model()
    return HTMLResponse(html.replace("Локальная Qwen · веб-версия", name + " · веб-версия"), headers={
        "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"
    })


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
                                           archive_only=True)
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
