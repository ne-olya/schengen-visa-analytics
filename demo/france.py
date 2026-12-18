"""Offline French visa search. Build with python3 demo/france.py --index."""
import json
import math
import re
import subprocess
import sys
import sqlite3
from datetime import date
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
INDEX = RUNTIME / "france.json"
RU = "https://france-visas.gouv.fr/ru/russie"
GUIDE = "https://www.france-visas.gouv.fr/en/web/france-visas/la-demarche"
ENTRY = "https://france-visas.gouv.fr/en/votre-arrivee-en-france"
EXTRA = [
    (RU, "Как подать на визу из России куда обращаться записаться можно ли сейчас податься без записи",
     "В России заявления принимают 18 центров VFS Global по предварительной записи. Доступные категории проверяют на странице записи VFS. Наличие свободных мест эта справка не показывает."),
    (RU, "За меня муж жена родственник доверенность представитель личное присутствие",
     "Если биометрия сдана за предыдущие 59 месяцев, документы может подать супруг, ребёнок или родитель с подтверждением родства либо представитель с нотариальной доверенностью."),
    (RU, "Кто подписывает анкету ребенка несовершеннолетний дети родители опекун",
     "До 18 лет анкету подписывает родитель или законный опекун. Он же может подать заявление за ребёнка."),
    (GUIDE, "Повторно сдавать отпечатки пальцев биометрия повторное использование",
     "Если отпечатки для предыдущей визы сданы менее 59 месяцев назад, их могут использовать повторно. Освобождение от личной явки возможно, но не гарантировано."),
    (GUIDE, "Официальный срок рассмотрения решения как долго ждать дней",
     "Обычно решение принимают за 15 дней. В отдельных случаях рассмотрение может занять до 45 дней. Это срок рассмотрения заявления, ожидание записи сюда не входит."),
    (ENTRY, "Деньги на границе сколько средств в сутки бронь отель гостиница проживание",
     "При въезде во Францию ориентир при брони отеля — 65 евро в день, без брони — 120 евро. При частичной брони каждый период считают по своей ставке. Это требования на границе."),
    (ENTRY, "Какие расходы покрывает медицинская страховка полис страхование",
     "При въезде требуется подтверждение страхования на весь срок пребывания во Франции. Покрытие включает медицинские расходы, стационар, медицинскую репатриацию и расходы в случае смерти."),
    (GUIDE, "Сколько фото фотографии какой формат снимки",
     "Для заявления нужны две недавние фотографии стандарта ICAO."),
    (GUIDE, "Срок действия загранпаспорта пустые чистые страницы после выезда",
     "Для короткой поездки нужен паспорт, выданный менее 10 лет назад, с двумя или более чистыми страницами. По общему правилу он должен действовать ещё минимум три месяца после планируемого выезда из Шенгена."),
]

def encode(lines):
    command = [str(RUNTIME / "llama/llama-embedding"), "-m", str(next(RUNTIME.glob("qwen*.gguf"))),
               "--pooling", "mean", "--embd-output-format", "array", "-ngl", "0", "-t", "4",
               "--no-escape", "-p", "\n".join(lines)]
    result = subprocess.run(command, capture_output=True, check=True, timeout=45)
    vectors = json.loads(result.stdout)
    if len(vectors) != len(lines):
        raise ValueError("Unexpected embedding count")
    return vectors

def build():
    html = (ROOT / "vizavi-france-demo.html").read_text()
    faq = json.loads(html.split('id="demo-data">')[1].split('</script>')[0])["questions"]
    rows = [(q["source"], q["question"] + " " + q["label"], q["answer"]) for q in faq] + EXTRA
    vectors = []
    for i in range(0, len(rows), 4):
        vectors.extend(encode([row[1] for row in rows[i:i+4]]))
    tmp = INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(list(zip(rows, vectors)), ensure_ascii=False))
    tmp.replace(INDEX)

STOP = set("как мне можно ли для какая какие какой сколько что где есть надо нужно нужен нужна это при после францию франции визу виза визы визе шенген подаче подачи через или если без еще чтобы меня будет".split())

def terms(text):
    words = re.findall(r"[а-яa-z0-9]+", text.lower().replace("ё", "е"))
    aliases = {"денег": "деньг", "фотки": "фотог", "снимк": "фотог", "пальц": "отпеч",
               "пятил": "небио", "дакти": "отпеч", "отель": "отел", "отеля": "отел"}
    return Counter(aliases.get(word[:5], word[:5]) for word in words if len(word) >= 3 and word not in STOP)


def rank(question, rows):
    if not rows:
        return []
    docs = [terms(title + " " + answer) for (_, title, answer), _ in rows]
    avg = sum(map(lambda d: sum(d.values()), docs)) / len(docs)
    query = terms(question)
    weights = {word: math.log((len(rows)+1)/(0.5+sum(word in d for d in docs))) for word in query}
    vector = encode([" ".join(question.split())])[0]
    ranked = []
    for ((url, title, answer), embedding), doc in zip(rows, docs):
        norm = 1.2 * (0.25 + 0.75 * sum(doc.values()) / avg)
        bm25 = sum(weights[w] * doc[w] * 2.2 / (doc[w] + norm) for w in query if w in doc)
        cosine = sum(a*b for a,b in zip(vector, embedding))
        score = bm25 + 8 * (cosine - 0.85)
        ranked.append((score, bm25, cosine, url, answer))
    return sorted(ranked, key=lambda row: row[0], reverse=True)


def search(question, *, ranked=None):
    # General document checklists do not establish specific employment or bank requirements.
    query = question.lower().replace("ё", "е")
    if re.search(r"справк|работодател|самозанят|зарплат|выписк|остаток|остатк|на счет|банк|доход", query):
        return []
    if ranked is None:
        ranked = rank(question, json.loads(INDEX.read_text()))
    return [dict(url=url, text=answer) for score, lexical, similarity, url, answer in ranked[:1]
            if score >= ranked[0][0]*0.64 and lexical >= 0.65]


EVENTS = {"submitted": "подача", "approved": "одобрение", "refused": "отказ",
          "passport_ready": "паспорт готов", "passport_received": "получение паспорта",
          "booked": "запись", "search_started": "поиск записи", "withdrawn": "отзыв"}


def describe(card):
    fields = [card["filing_city"] or "город не указан"]
    dates = {}
    for event in card["events"]:
        kind = event["type"]
        if kind in EVENTS:
            fields.append((EVENTS[kind] + " " + (event["date"] or "")).strip())
            if event["date"]:
                dates.setdefault(kind, date.fromisoformat(event["date"]))
    end = next((dates[k] for k in dates if k in ("approved", "refused", "passport_ready")), None)
    if end and "submitted" in dates and end >= dates["submitted"]:
        fields.append(f"от подачи до решения или готовности: {(end-dates['submitted']).days} дн.")
    return " · ".join(fields)


def case_rows():
    html = (ROOT / "vizavi-france-demo.html").read_text()
    cards = json.loads(html.split('id="demo-data">')[1].split('</script>')[0])["cards"]
    feed = RUNTIME / "france-feed.json"
    if feed.exists():
        cards.extend(json.loads(feed.read_text())["cards"])
    texts = [describe(c) for c in cards]
    with sqlite3.connect(RUNTIME / "cases.sqlite", timeout=60) as db:
        db.execute("CREATE TABLE IF NOT EXISTS embeddings (body TEXT PRIMARY KEY, vector TEXT)")
        cache = {text: json.loads(vec) for text, vec in db.execute("SELECT body, vector FROM embeddings")}
        missing = list(dict.fromkeys(t for t in texts if t not in cache))
        for i in range(0, len(missing), 6):
            batch = missing[i:i+6]
            for text, vector in zip(batch, encode(batch)):
                db.execute("INSERT OR REPLACE INTO embeddings VALUES (?, ?)", (text, json.dumps(vector)))
                cache[text] = vector
    return [((c["case_id"], "", text), cache[text], c) for c, text in zip(cards, texts)]


def search_cases(question, city, outcome):
    query = question.lower()
    required = set()
    if re.search("забрал|получили паспорт|получение паспорта|выдач", query):
        required.add("passport_received")
    if re.search("готовност|паспорт готов", query):
        required.add("passport_ready")
    if re.search("запис", query):
        required.add("booked")
    if re.search("подач|подал", query):
        required.add("submitted")
    rows = []
    for row, vector, card in case_rows():
        if city != "Все города" and city != (card["filing_city"] or "Не указан"):
            continue
        if outcome and card["outcome"] != outcome:
            continue
        if re.search("срок|дней|ждал|рассмотр", query) and "от подачи до решения" not in row[2]:
            continue
        if not required.issubset({e["type"] for e in card["events"]}):
            continue
        rows.append((row, vector))
    return [dict(case_id=cid, text=text) for _, _, _, cid, text in rank(question, rows)[:5]]


if __name__ == "__main__":
    if sys.argv[1:] == ["--index"]:
        build()
    elif sys.argv[1:] == ["--index-cases"]:
        print(len(case_rows()))
    elif sys.argv[1:2] == ["--cases"]:
        print(json.dumps(search_cases(sys.stdin.read(), *sys.argv[2:]), ensure_ascii=False))
    else:
        print(json.dumps(search(sys.stdin.read()), ensure_ascii=False))
