"""Conservative retrieval checks. These are evidence signals, not an entailment model."""

import re
import unicodedata

import numpy as np


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return " ".join(re.sub(r"[-‐–‑]", " ", text).split())


# Controlled vocabulary shared by the query and passage analyzers. Look for
# specific objects before general words such as 'visa' or 'documents'.
PATTERNS = {
    "photograph": r"фотограф|фото\b|photos?\b|foto\b",
    "passport": r"паспорт|passport|passaporto",
    "fees": r"консульск\w* сбор|визов\w* сбор|visa fee|visa cost|тариф\w* на виз|diritti consolari",
    "appointment": r"запис|appointment|appuntamento",
    "bank": r"банк|выписк|bank|conto bancario",
    "booking": r"проживан|размещен|жиль[яе]|alloggio|accommodation",
    "visa_fee": r"стоимость визы|стоит виза|сбор за визу|visa cost|cost of the visa|visa fee",
    "eligibility": r"пребывани|находиться|stay up to|allowed stay",
    "checklist": r"перечень|список документ|необходимые документ|list of documents|чек лист",
    "payment": r"оплат|платеж|платит|payment|pagament|pagare|уплат",
    "refund": r"верн\w* (?:\w+ ){0,3}(?:деньг|взнос|сбор|сумм)|возврат|возвраща\w* (?:ли )?(?:деньг|сбор)|refund|rimborso|отмен\w* (?:поезд|пребыв)|cancelation",
    "receipt": r"квитанц|ricevuta|receipt|\bчек\b(?! лист)|подтверд\w* оплат|показать.+оплат",
    "fingerprints": r"отпечат|дактилоскоп|fingerprint|impront",
    "minor": r"ребен|дет[еиья]|подрост|школьни|несовершеннолет|minor[ie]?|children|child\b|родител|genitori|свидетельств\w* о рождении",
    "appeal": r"обжал|жалоб|апелляц|appeal|rapo|ricorso",
    "work": r"трудов|занятост|работ[аеуьы]|employment|lavorativ|datore",
    "business": r"\bип\b|предприним|егрип|бизнес|business|налогов|инн\b",
    "additional": r"доне[сc]|дополнител\w* документ|дозапрос|запрос\w* еще|additional documents|integrazioni|approfondimenti",
    "overseas": r"заморск|overseas|outre mer",
    "family": r"член\w* семь|родственник|супруг|family|familiari|spouse",
    "car": r"машин|автомоб|водительск|авто\b|car\b|vehicle",
    "flight": r"авиабилет|перелет|самолет|aerea|flight",
    "invitation": r"приглашен|invitation|invito|приглашающ",
    "consent": r"согласи|разрешени\w* родител|autorizzazione|parental consent",
    "sponsor": r"спонсор|sponsor",
    "pension": r"сфр\b|пенсионн|социальн\w* фонд|стаж|pension",
    "copies": r"копи[йяюеи]|ксеро|copia|copies|photocopy",
    "visa_type": r"тип виз|категори\w* виз|type [acd]\b|type of visa",
    "multiple": r"мультивиз|многократ|multiple entry",
    "hotel": r"отел|гостиниц|hotel|alberghier",
    "relative": r"срок|дн[ея]|день\b|месяц|сколько времени|период|долго|days?|months?|giorni|mesi|срока",
    "money": r"евро|рубл|руб\b|€|\beur\b|стоит|стоимост|тариф|сумм",
    "route": r"маршрут|itinerary|route|границ|border|пересечен",
    "denial": r"отказ|refus|reject|diniego",
    "visa_form": r"анкет|application form|formulario|заполн",
    "residence": r"пропис|регистр[а-я]+ по месту|мест[ае] жительств|resident|residenza|проживающ",
    "self_employed": r"самозанят|self employed|кнд\b",
    "signature": r"подпис|подпись|signature|signed|firmato",
    "guardianship": r"опек|guardian",
    "service": r"сервисн\w* сбор|service (?:fee|charge)|услуг\w* (?:центра|vfs)",
    "insurance": r"страхов|страхован|полис|insurance|assicurazione",
    "support": r"финанс|средств|денег|resources|sussistenza|finanziari",
}
PATTERNS = {k: re.compile(v) for k, v in PATTERNS.items()}

# Requests about ancillary services need a direct mention, even if a visa
# document is otherwise similar. Do not equate fees for two different services.
OBJECTS = [
    re.compile(s)
    for s in (
        r"парков|стоянк|parking",
        r"смс|sms",
        r"камер\w* хранен|locker",
        r"фотокабин|фотоавтомат|photo booth",
        r"доставк|курьер|courier|delivery",
        r"очеред|queue",
        r"ксерокс|копировальн|photocopier",
        r"wi fi|вай фай",
        r"туалет|restroom",
        r"переводчик|interpreter",
        r"нотариус|notary",
        r"такси|taxi",
        r"инвалидн\w* коляск|wheelchair",
        r"скидк|discount",
    )
]
PRICE = re.compile(r"(?:€|eur|руб|₽|евро)\s*\d|\d\s*(?:€|eur|руб|₽|евро)")
DURATION = re.compile(
    r"\d+\s*(?:рабочих |календарных |working )?(?:дн|ден|год|лет|мес|час|минут|day|month|week|year|giorn|mes[ei])"
)
LIVE = re.compile(
    r"свободн\w* (?:дат|мест|слот|окн)|наличи\w* слот|слот.+(?:откро|сегодня|завтра)|откро\w* .{0,30}слот|вероятност|шанс\w* одобр|курс (?:валют|биткоин)"
)
SPECIFIC = {
    "refund",
    "receipt",
    "fingerprints",
    "appeal",
    "business",
    "overseas",
    "additional",
    "consent",
    "pension",
    "sponsor",
    "car",
    "self_employed",
    "guardianship",
    "service",
}


def concepts(text):
    return {name for name, pattern in PATTERNS.items() if pattern.search(text)}


def supported(query, required, text, features):
    if LIVE.search(query):
        return False
    if any(p.search(query) and not p.search(text) for p in OBJECTS):
        return False
    if (required & SPECIFIC) - features:
        return False
    asks_price = re.search(
        r"сколько стоит|по какому тарифу|размер\w* (?:сбор|платеж)|стоимост|сколько составля\w* .{0,20}сбор",
        query,
    )
    if asks_price and (
        not PRICE.search(text)
        or not (
            required - {"relative", "money", "payment"}
            or any(p.search(query) for p in OBJECTS)
        )
    ):
        return False
    asks_duration = re.search(
        r"сколько (?:дней|времени|минут|месяцев)|как долго|за какой период", query
    )
    return not (asks_duration and not DURATION.search(text))


def reciprocal(dense, lexical):
    scores = np.zeros(len(dense))
    for channel in (dense, lexical):
        order = np.argsort(-channel, kind="stable")
        scores[order] += (channel[order] > 0) / (60 + np.arange(1, len(order) + 1))
    return scores
