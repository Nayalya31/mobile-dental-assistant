"""Local section-level retrieval. Only the fixed, reviewed Markdown corpus is indexed."""
import hashlib
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from . import local_ai
from .terminology import definition
from .config import DATA, ROOT

APPROVED = (
    "01_scope.md", "02_patient_card.md", "03_fdi.md", "04_print_legend.md",
    "05_dictation.md", "06_exam_record.md", "07_attachments.md",
    "08_confirmation_print.md", "09_microphone.md", "10_data_separation.md",
    "11_mobile_login.md",
    "12_local_connection.md",
    "14_visit_versions.md",
    "15_backup_restore.md",
    "16_glossary_usage.md",
    "18_training_cards.md",
    "19_anterior_teeth.md", "20_premolars.md", "21_molars.md", "22_canal_difficulty.md",
)
EMPTY = "В базе знаний нет подтверждённого ответа на этот вопрос. Уточните вопрос или обратитесь к владельцу проекта."
# Search vocabulary for the small Russian corpus. It only affects ranking.
# Every displayed fact and citation must still come from an actual indexed section.
TOPICS = {
    "II класс по Блэку в поле «Диагноз»": r"бл[эе]к[ау]|п[ао]блеса",
    "Пароль и сеанс на телефоне": r"парол|сеанс|войти|авторизац|cookie",
    "Адрес кабинета в локальной сети": r"wi.?fi|вай.?фай|адрес.{0,18}(?:кабинет|телефон)|не открывается.{0,12}кабинет|установ.{0,15}сертификат",
    "Формат, размер и разрешение снимка": r"размер.{0,18}(?:файл|сним|фото)|(?:файл|снимок|фото).{0,14}(?:больш|тяжел)|мегабайт|\b(?:ми?б|heic|jpeg|png)\b|миллион.{0,8}пиксел",
    "Конфликт версий черновика": r"другом устройстве|двух устройствах|конфликт версий|одновременно.{0,16}(?:редакт|визит)|устаревш.{0,9}верси",
    "Резервная копия и восстановление": r"резервн.{0,10}коп|восстанов.{0,18}(?:картотек|базу|копи)|бэкап|бекап",
    "Как пользоваться справочником сокращений": r"по произношению|справочник.{0,8}сокращений|поиск.{0,16}термин|услышанн.{0,10}названи",
    "Повторное прослушивание и сверка речи": r"прослуш|переслуш|ошиб.{0,15}распознаван|сверить.{0,16}расшифровк",
    "Пробный осмотр на учебной карте": r"учебн.{0,8}карт|пробн.{0,8}осмотр|потрениров|демонстрационн.{0,8}карт",
    "Возможности кабинета": r"назначени|возможност|для чего|кого предназнач|(?:сколько|число|количество).{0,14}(?:врач|стоматолог)",
    "Границы прототипа": r"самостоятельн|подбер|назнач[аи]|подобр|постав.{0,10}диагноз|интерпрет|расшифр.{0,14}снимок|электронн.{0,15}карт",
    "Поля карточки": r"поля карточ|номер карт|фио|данные пациент|вести карточ|заполн.{0,12}карт",
    "Поиск осмотра по дате": r"истори.{0,12}визит|по дат|найти осмотр|осмотр за|предыдущ.{0,8}визит",
    "Как читать код FDI": r"код.{0,8}fdi|зуб[а-я]*\s+\d{2}\b|средней лини|\d{2}.{0,12}квадрант",
    "Порядок отображения": r"нижний ряд|верхний ряд|порядок отображ|порядок на схем",
    "Полные названия и обозначения": r"сокращени|обозначени|легенд|букв[а-я]*\s+[срп]\b|расшифр.{0,15}букв|\b[срп]\s*[,]\s*[срп]\b",
    "Порядок диктовки квадрантов": r"дикт.{0,15}квадрант|поряд.{0,20}дикт|квадрант.{0,10}поряд|начать дикт",
    "Что попадает в черновик": r"подозрен|оговорк|не назва|неназван|поверхност",
    "Как обработать неоднозначность": r"неоднознач|нечетк|неясн|два номер|\d{2}\s+или\s+\d{2}",
    "Разделы осмотра": r"раздел.{0,15}(осмотр|заполн)|после формул|формула готова|анамнез",
    "Клавиатурный и голосовой ввод": r"голос|добав.{0,15}(фраз|текст)|дополн.{0,10}текст|сохранит.{0,15}введ|комментар",
    "Авторство клинических сведений": r"кто.{0,18}диагноз|допиш.{0,16}диагноз|определя.{0,10}лечени|со слов врач",
    "Как добавить снимок": r"камер|пленк|привяз.{0,18}(зуб|сним|файл)|загруз.{0,14}(файл|изображ|фото|сним)|предпросмотр",
    "Перед сохранением": r"перед сохран|подтверд.{0,12}визит|перед подтвержд",
    "Печатная запись": r"после печат|на печат|как (?:рас)?печат|что (?:видно|появится|будет|входит|содержится|указано|отображается).{0,20}(?:рас)?печат|открыть печат|печатн.{0,14}(форм|верси)|бумажн.{0,12}карт",
    "Как продолжить осмотр": r"микрофон|отказ.{0,12}доступ|ручной ввод",
    "Что проверить для диктовки": r"микрофон|https|сертификат|разрешение браузера",
    "Карточки и доступ": r"доступ.{0,12}карточ|резервн.{0,8}коп|хран.{0,14}карточ|учетн.{0,8}запис",
    "Справочный индекс": r"справочн.{0,12}(поиск|индекс)|индекс|попад.{0,12}баз|справочн.{0,15}карточ",
}
# Tooth numbers provide anatomical context only in a question about morphology.
ANATOMY = r"анатом|строени|канал|корн|корен|кореш|усть|устьев|[мm][бb]2|апикальн|верхушк|рабоч.{0,4} длин|премоляр|моляр|клык|резец|резц|проходимост"
DIFFICULTY = r"не уда[её]тся|не мог[уы]|не получ|не про[шйх]|не удалось|не до[хй]|трудн|сложн|проходимост|препятств|кальциф|облитер|искрив|сужен|как пройти|инструмент|файл|тактик|дальше|что делать|рабоч.{0,4} длин|на какую глубину"
ANATOMY_DOCS = {"KB-19", "KB-20", "KB-21", "KB-22"}


def anatomy_headings(query):
    if not re.search(ANATOMY, query):
        return set()
    headings = set()
    numbers = re.findall(r"\b([1-4])([1-8])\b", query)
    if re.search(r"резц|резец|клык|клыч", query) or any(t in "123" for _, t in numbers):
        headings.add("Каналы резцов и клыков")
    if "премоляр" in query or any(t in "45" for _, t in numbers):
        headings.add("Корни и каналы премоляров")
    molar = re.search(r"\bмоляр", query) and not re.search(r"молочн|мудрости|треть.{0,5} моляр", query)
    upper = re.search(r"верхн|[мm][бb]2", query)
    lower = re.search(r"нижн|[сc]-образ", query)
    if re.search(r"[мm][бb]2", query) or (molar and (upper or not lower)) or any(q in "12" and t in "67" for q, t in numbers):
        headings.add("Корни и каналы верхних моляров")
    if re.search(r"[сc]-образ", query) or (molar and (lower or not upper)) or any(q in "34" and t in "67" for q, t in numbers):
        headings.add("Корни и каналы нижних моляров")
    if re.search(r"апикальн|верхушк|рабоч.{0,4} длин", query):
        headings.add("Верхушка корня и апикальное отверстие")
    if re.search(DIFFICULTY, query):
        headings.add("Почему канал бывает трудно пройти полностью")
    if "канал" in query and re.search(r"запис|зафикс|оформ|черновик", query):
        headings.add("Как записать наблюдение врача о прохождении")
    if not headings and re.search(r"анатоми.{0,12}зуб|строени.{0,12}зуб|вариант.{0,16}канал|систем.{0,10}канал", query):
        headings.update(("Каналы резцов и клыков", "Корни и каналы премоляров",
                         "Корни и каналы верхних моляров", "Корни и каналы нижних моляров"))
    return headings


STOP = set("как какой какая какое какие каком который куда чего где что для после еще сейчас нужно необходимо может можно будет будет ли сможет или что это мне меня делать сделать работы работает работать можно ваш вашими вы кто если есть этот этим этой меня нужно такой также учётом отвечает чем почему него узнать вводить кабинет вопрос пожалуйста мой про".split())
STOP_STEMS = {w[:5] for w in STOP}
TOKEN = re.compile(r"[а-яёa-z]+|\d+", re.I)


def words(text):
    return [w[:5] for w in TOKEN.findall(text.lower().replace("ё", "е"))
            if w[:5] not in STOP_STEMS and (len(w) > 2 or w.isdigit())]


def sections():
    base = ROOT / "knowledge_base"
    if base.is_symlink():
        raise ValueError("Каталог базы знаний должен находиться в проекте.")
    for filename in APPROVED:
        path = base / filename
        if path.is_symlink() or path.resolve().parent != base.resolve():
            raise ValueError(f"Недопустимый путь базы знаний: {filename}")
        source = path.read_text(encoding="utf-8")
        doc = f"KB-{filename[:2]}"
        meta = re.match(r"---\n(.*?)\n---\n", source, re.S)
        if not meta or not re.search(rf"^id:\s*{doc}\s*$", meta[1], re.M):
            raise ValueError(f"Неверный ID документа {filename}")
        for match in re.finditer(r"^## (.+?)\n(.*?)(?=^## |\Z)", source, re.M | re.S):
            heading, body = (part.strip() for part in match.groups())
            if heading and body:
                yield doc, heading, body, str(Path("knowledge_base") / filename)


def connect():
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = sqlite3.connect(DATA / "knowledge.sqlite3", timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def build_index(semantic=False):
    entries = list(sections())
    embedding_tag = os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")
    digest = hashlib.sha256(json.dumps([2, entries], ensure_ascii=False).encode()).hexdigest()
    with closing(connect()) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS kb_state (fingerprint TEXT, semantic INTEGER)")
        conn.execute("CREATE TABLE IF NOT EXISTS kb_embedding (model TEXT)")
        state = conn.execute("SELECT * FROM kb_state").fetchone()
        if state and state["fingerprint"] == digest and not semantic:
            return {"documents": len(APPROVED), "sections": len(entries), "semantic": bool(state["semantic"])}
        vectors = local_ai.embed([f"{heading}\n{body}" for _, heading, body, _ in entries]) if semantic else []
        if semantic and (len(vectors) != len(entries) or not vectors or not vectors[0]
                         or any(len(v) != len(vectors[0]) or not all(map(math.isfinite, v)) for v in vectors)):
            raise ValueError("Модель вернула неполный набор эмбеддингов")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS sections (id INTEGER PRIMARY KEY, doc TEXT, heading TEXT, body TEXT, path TEXT, vector TEXT)")
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS kb_terms USING fts5(heading, body)")
        conn.execute("DELETE FROM kb_terms")
        conn.execute("DELETE FROM sections")
        for key, (doc, heading, body, path) in enumerate(entries, 1):
            vector = json.dumps(vectors[key-1]) if semantic else None
            conn.execute("INSERT INTO sections VALUES (?,?,?,?,?,?)", (key, doc, heading, body, path, vector))
            conn.execute("INSERT INTO kb_terms(rowid,heading,body) VALUES (?,?,?)",
                         (key, " ".join(words(heading)), " ".join(words(body))))
        conn.execute("DELETE FROM kb_state")
        conn.execute("INSERT INTO kb_state VALUES (?,?)", (digest, int(semantic)))
        conn.execute("DELETE FROM kb_embedding")
        if semantic:
            conn.execute("INSERT INTO kb_embedding VALUES (?)", (embedding_tag,))
    return {"documents": len(APPROVED), "sections": len(entries), "semantic": semantic}


def cosine(a, b):
    if not a or len(a) != len(b):
        return 0
    norm = math.sqrt(sum(x*x for x in a) * sum(x*x for x in b))
    return sum(x*y for x, y in zip(a, b)) / norm if norm else 0


def search(question, conn):
    tokens = set(words(question))
    if not tokens:
        return [], "lexical"
    rows = conn.execute("SELECT * FROM sections ORDER BY id").fetchall()
    lexical = {r[0]: max(0, -r[1]) for r in conn.execute(
        "SELECT rowid, bm25(kb_terms,2,1) FROM kb_terms WHERE kb_terms MATCH ?",
        (" OR ".join(sorted(tokens)),))}
    normalized = question.casefold().replace("ё", "е")
    query_vector = None
    current_tag = os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")
    tag = conn.execute("SELECT model FROM kb_embedding").fetchone()
    if rows and rows[0]["vector"] and tag and tag[0] == current_tag:
        try:
            query_vector = local_ai.embed([question])[0]
        except (local_ai.ModelUnavailable, IndexError, ValueError):
            pass
    anatomical = anatomy_headings(normalized)
    ranked = []
    for row in rows:
        topic = TOPICS.get(row["heading"])
        anatomy_match = row["heading"] in anatomical
        if row["doc"] in ANATOMY_DOCS and not anatomy_match:
            continue
        anchored = anatomy_match or bool(topic and re.search(topic, normalized))
        if anatomical and row["heading"] == "Как читать код FDI" and "квадрант" not in normalized and "код" not in normalized:
            anchored = False
        weight = lexical.get(row["id"], 0)
        dense = cosine(query_vector, json.loads(row["vector"])) if query_vector else 0
        if anchored or weight > 1.0 or dense >= .56:
            score = 2 * anatomy_match + 2.3 * anchored + math.log1p(weight) / 2 + 1.5 * dense
            ranked.append((score, anchored, row))
    ranked.sort(key=lambda hit: hit[0], reverse=True)
    has_topic = any(hit[1] for hit in ranked)
    if not has_topic and not query_vector:
        vocabulary = {term for row in rows for term in words(row["heading"] + " " + row["body"])}
        if len(tokens & vocabulary) * 2 < len(tokens):
            return [], "lexical"
    selected = [row for score, anchor, row in ranked
                if anchor or (not has_topic and score >= ranked[0][0] * .72)][:4]
    return selected, "hybrid" if query_vector else "lexical"


def unknown_parts(question, corpus):
    """Split independently answerable questions and keep absent explicit capabilities separate."""
    parts = re.split(r"[?!.]+|(?:\s+и\s+|,\s*)(?=како|каки|кака|сколько|поддерж|можно ли)", question, flags=re.I)
    missing, supported = [], []
    qualifiers = (
        (r"размер|мегабайт|мб\b|лимит|сколько.{0,10}вес", "пределе размера файла"),
        (r"экспорт", "возможности экспорта"),
        (r"дозиров", "дозировках"),
        (r"импорт", "возможности импорта"),
        (r"интеграц", "интеграции"),
    )
    for part in parts:
        if not part.strip():
            continue
        # The atlas covers only permanent anterior teeth, premolars and first/second molars.
        if re.search(ANATOMY, part, re.I) and re.search(r"\b(?:[1-4]8|[5-8][1-5])\b|молочн|мудрости|треть.{0,5} моляр", part, re.I):
            missing.append("строении молочных зубов и третьих моляров")
            continue
        gaps = [label for pattern, label in qualifiers if re.search(pattern, part, re.I)
                and not re.search(pattern, corpus, re.I)]
        for identifier in re.findall(r"\b[a-z][a-z\d_-]{2,}\b", part, re.I):
            if identifier.casefold() not in corpus.casefold():
                gaps.append(f"поддержке {identifier}")
        if gaps:
            missing.extend(gaps)
        else:
            supported.append(part)
    return list(dict.fromkeys(missing)), " ".join(supported)


PICK = {
    "type": "object", "properties": {
        "status": {"type": "string", "enum": ["answer", "partial", "conflict", "absent"]},
        "sections": {"type": "array", "items": {"type": "integer"}},
        "subject": {"type": "string"}},
    "required": ["status", "sections", "subject"], "additionalProperties": False,
}


def conflicting_statements(hits):
    # Detect explicit opposing assertions and incompatible upload limits offline.
    # Qwen also reviews the retrieved text for contradictions expressed less directly.
    limits = set()
    assertions = {}
    for row in hits:
        for sentence in re.split(r"[.!?\n]", row["body"]):
            claim = " ".join(TOKEN.findall(sentence.casefold()))
            if len(claim.split()) < 3:
                continue
            positive = re.sub(r"\bне ", "", claim)
            negated = positive != claim
            if positive in assertions and assertions[positive] != negated:
                return f"Источники расходятся по утверждению «{positive}». Сверьте его с владельцем проекта."
            assertions[positive] = negated
        for match in re.finditer(r"(?:лимит|максимальн[а-я]* размер|предел размера)[^.!?\n]{0,80}?(\d+(?:[.,]\d+)?)\s*(миб|гиб|мб|гб|мегабайт[а-я]*|гигабайт[а-я]*)", row["body"], re.I):
            value = float(match[1].replace(",", "."))
            unit = match[2].lower()
            base = 1024 if unit in {"миб", "гиб"} else 1000
            power = 3 if unit.startswith("г") else 2
            limits.add(round(value * base ** power))
    return "В источниках различается предельный размер файла. Сверьте значение с владельцем проекта." if len(limits) > 1 else ""


def answer(question):
    question = question.strip()
    if not question or len(question) > 2400:
        raise ValueError("Введите вопрос длиной от 1 до 2400 символов.")
    term = definition(question)
    if term:
        return {"answer": f"{term.name} — {term.meaning}.\n{term.explanation}",
                "sources": [{"id": "Справочник сокращений", "section": term.name, "path": "/help#glossary"}],
                "mode": "glossary", "retrieval": "glossary"}
    build_index()
    with closing(connect()) as conn:
        corpus = "\n".join(r[0] for r in conn.execute("SELECT body FROM sections"))
        missing, searchable = unknown_parts(question, corpus)
        hits, retrieval = search(searchable, conn) if searchable else ([], "lexical")
    empty = {"answer": EMPTY, "sources": [], "mode": "no_source", "retrieval": retrieval}
    if not hits:
        return empty
    # For clinical reference questions return the sourced passages verbatim.
    # This also keeps an unverified model-generated clinical conclusion out of a reply.
    if any(row["doc"] in ANATOMY_DOCS for row in hits):
        sources = [{"id": row["doc"], "section": row["heading"], "path": row["path"]} for row in hits]
        paragraphs = [row["body"] for row in hits]
        if missing:
            paragraphs.append("В базе знаний нет сведений о " + ", о ".join(missing) + ".")
        paragraphs.extend(f'Источник — {item["id"]}, § {item["section"]}' for item in sources)
        return {"answer": "\n\n".join(paragraphs), "sources": sources, "mode": "excerpts", "retrieval": retrieval}
    candidates = {r["id"]: r for r in hits}
    extracts = [(row, row["body"]) for row in hits]
    mode, conflict, model_status = "excerpts", "", "unavailable"
    normalized = question.lower().replace("ё", "е")
    anchored = {row["id"]: row for row in hits if row["heading"] in TOPICS
                and re.search(TOPICS[row["heading"]], normalized)}
    requested_terms = set(words(question))
    context = [{"section_id": r["id"], "source": f'{r["doc"]}, § {r["heading"]}', "text": r["body"]} for r in hits]
    system = (ROOT / "system_prompt.md").read_text(encoding="utf-8")
    system += ("\nОтвет будет собран из дословных фрагментов по твоему выбору. Верни JSON по схеме. "
               "В sections перечисли section_id всех фрагментов, которые вместе отвечают на ВСЕ части "
               "вопроса или задают важную оговорку. Для partial укажи неподтверждённый предмет "
               "в предложном падеже, для conflict укажи спорный пункт в subject. "
               "Если контекст подтверждает отрицательный ответ или запрещает запрошенное действие, "
               "это answer. При отдельном хранении данных вопрос о поиске пациента имеет отрицательный ответ. "
               "Для absent оставь sections пустым, для answer оставь subject пустым.")
    try:
        raw = local_ai.chat(system, "Контекст\n" + json.dumps(context, ensure_ascii=False) + "\n\nВопрос\n" + question, schema=PICK)
        result = json.loads(raw)
        if result["status"] == "absent":
            # For an explicit help topic, a directly matching passage remains useful
            # even if the model mistakes a documented negative answer for missing data.
            supported = [row for row in anchored.values()
                         if len(requested_terms.intersection(words(row["body"]))) >= 3]
            if not supported:
                return {**empty, "model_status": "absent"}
            extracts = [(row, row["body"]) for row in supported]
            model_status = "absent"
        elif result["status"] not in {"answer", "partial", "conflict"}:
            raise ValueError("Неверный статус ответа")
        else:
            chosen = dict.fromkeys(result["sections"])
            if not chosen or any(key not in candidates for key in chosen):
                raise ValueError("Нужны существующие разделы в контексте")
            # Retain explicit subtopics (tooth position, dictation order, etc.)
            # when the model selects just one part of a compound question.
            for key in anchored:
                chosen.setdefault(key)
            extracts = [(candidates[key], candidates[key]["body"]) for key in chosen]
            subject = result["subject"].strip()[:180]
            covered = {term for _, excerpt in extracts for term in words(excerpt)}
            if result["status"] == "partial" and subject and not missing and set(words(subject)) - covered:
                missing.append(subject)
            if result["status"] == "conflict":
                conflict = f"Уточните спорный пункт «{subject}» у владельца проекта." if subject else "Уточните противоречащие сведения у владельца проекта."
            mode, model_status = "qwen", result["status"]
    except (local_ai.ModelUnavailable, ValueError, TypeError, KeyError, AttributeError):
        pass
    blocks = [quote for _, quote in extracts]
    ambiguous = re.search(r"\b([1-4][1-8])\s+или\s+([1-4][1-8])\b", question, re.I)
    if ambiguous and any(row["doc"] == "KB-05" for row, _ in extracts):
        blocks.insert(0, f"Уточните, пожалуйста, какой номер указал врач — {ambiguous[1]} или {ambiguous[2]}?")
    local_conflict = conflicting_statements(hits)
    if local_conflict:
        # Retain both sides even if a model selected only one claim.
        extracts = [(row, row["body"]) for row in hits]
        blocks = [quote for _, quote in extracts]
    if conflict or local_conflict:
        blocks.insert(0, local_conflict or conflict)
    if missing:
        blocks.append("В базе знаний нет сведений о " + ", о ".join(dict.fromkeys(missing)) + ". Уточните у владельца проекта.")
    sources = [{"id": candidates[key]["doc"], "section": candidates[key]["heading"], "path": candidates[key]["path"]}
               for key in dict.fromkeys(row["id"] for row, _ in extracts)]
    blocks.append("\n".join(f'Источник — {s["id"]}, § {s["section"]}' for s in sources))
    return {"answer": "\n\n".join(blocks), "sources": sources, "mode": mode, "retrieval": retrieval, "model_status": model_status}
