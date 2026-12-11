"""Use the real section index and questions from the provided evaluation file."""
import json
import os
import re
import shutil
from contextlib import closing

import pytest

from clinic import knowledge as kb


CASES = [
    ({"KB-03", "KB-05"}, ("шестым", "справа", "слева")),
    ({"KB-04"}, ("Кариес", "Пульпит", "Пломбированный")),
    ({"KB-05"}, ("26 или 27?", "подозрение на пульпит", "пустыми")),
    ({"KB-06"}, ("Анамнез", "добавляется", "указал врач")),
    ({"KB-02", "KB-08"}, ("по дате", "После подтверждения")),
    ({"KB-09"}, ("клавиатуры", "HTTPS", "разрешение")),
    ({"KB-10"}, ("отдельно от индекса",)),
    ({"KB-07"}, ("выбери готовое фото", "10 МиБ", "JPEG")),
    ({"KB-01", "KB-06"}, ("со слов врача", "Клиническую оценку даёт врач")),
    (set(), ("нет подтверждённого ответа",)),
]


EXTRA_CASES = [
    ("После ввода пароля снова открылась форма", "KB-11", "сеанс"),
    ("Какой адрес кабинета вводить на телефоне?", "KB-12", "8443"),
    ("Как загрузить HEIC с телефона?", "KB-07", "JPEG"),
    ("Что делать, если запись изменилась на другом устройстве?", "KB-14", "обновите страницу"),
    ("Как восстановить картотеку из копии?", "KB-15", "DENTAL_DATA"),
    ("Что значит 2 класс паблеса в диагнозе?", "KB-16", "II класс по Блэку"),
    ("Как найти название материала по произношению?", "KB-16", "AHfil"),
    ("Как повторно прослушать фрагмент диктовки?", "KB-05", "последний фрагмент"),
    ("Какие варианты каналов у зуба 31?", "KB-19", "вновь соединиться"),
    ("Опишите строение корней зуба 14", "KB-20", "щёчный и нёбный"),
    ("Что означает MB2 у зуба 16?", "KB-21", "мезиально-щёчном"),
    ("Как устроены каналы зуба 37?", "KB-21", "С-образная система"),
    ("При пульпите не получается пройти канал полностью. Какой файл взять?", "KB-22", "определяет врач"),
    ("Как записать, что канал не прошёл полностью?", "KB-22", "оставляют пустыми"),
    ("Чем апикальное отверстие отличается от верхушки?", "KB-22", "в стороне от верхушки"),
    ("Как потренироваться на учебной карте?", "KB-18", "УЧ-001"),
]


@pytest.mark.parametrize("question,doc,phrase", EXTRA_CASES)
def test_extended_corpus(offline, question, doc, phrase):
    result = kb.answer(question)
    assert doc in {s["id"] for s in result["sources"]}
    assert phrase in result["answer"]


def test_anatomy_scope_and_guidance(offline, monkeypatch):
    def unexpected_chat(*args, **kwargs):
        pytest.fail("Ответ о прохождении должен состоять из справочных фрагментов")
    monkeypatch.setattr(kb.local_ai, "chat", unexpected_chat)
    result = kb.answer("При пульпите зуба 36 не могу пройти канал, какой инструмент выбрать?")
    assert {item["id"] for item in result["sources"]} == {"KB-21", "KB-22"}
    assert "рабочую длину, выбор инструмента и дальнейшую тактику определяет врач" in result["answer"]
    for tooth in ("зуба 48", "зуба 65", "молочного резца"):
        result = kb.answer(f"Сколько каналов у {tooth}?")
        assert result["mode"] == "no_source"


def test_partial_with_extended_corpus(offline):
    result = kb.answer("Как загрузить фото плёнки и поддерживается ли экспорт в DICOM?")
    assert "KB-07" in {s["id"] for s in result["sources"]}
    assert "нет сведений" in result["answer"] and "DICOM" in result["answer"]


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.setattr(kb, "DATA", tmp_path / "index")

    def unavailable(*args, **kwargs):
        raise kb.local_ai.ModelUnavailable("Локальная модель отключена для этой проверки")

    monkeypatch.setattr(kb.local_ai, "chat", unavailable)
    monkeypatch.setattr(kb.local_ai, "embed", unavailable)
    return re.findall(r"^## Вопрос\n\n(.*)", (kb.ROOT / "test_input.md").read_text(), re.M)


@pytest.mark.parametrize("idx", range(10), ids=[f"T{i:02}" for i in range(1, 11)])
def test_questions_from_real_index(offline, idx):
    result = kb.answer(offline[idx])
    docs, expected = CASES[idx]
    assert {s["id"] for s in result["sources"]} == docs
    assert all(word in result["answer"] for word in expected)
    for source in result["sources"]:
        assert f'Источник — {source["id"]}, § {source["section"]}' in result["answer"]
        assert f'\n## {source["section"]}\n' in (kb.ROOT / source["path"]).read_text()
    assert result["retrieval"] == "lexical"
    assert ("Источник —" in result["answer"]) == bool(docs)


def test_approved_files_only(offline, tmp_path, monkeypatch):
    copy = tmp_path / "project"
    shutil.copytree(kb.ROOT / "knowledge_base", copy / "knowledge_base")
    (copy / "knowledge_base" / "unapproved.md").write_text("EXCLUDED")
    (copy / "record.md").write_text("EXCLUDED")
    monkeypatch.setattr(kb, "ROOT", copy)
    assert kb.build_index() == {"documents": 20, "sections": 36, "semantic": False}
    with closing(kb.connect()) as conn:
        assert not conn.execute("select id from sections where body like '%EXCLUDED%'").fetchone()


def test_embedding_refresh_is_atomic(offline, monkeypatch):
    monkeypatch.setattr(kb.local_ai, "embed", lambda inputs: [[0.5, 0.5]] * len(inputs))
    assert kb.build_index(semantic=True)["semantic"]
    assert kb.answer(offline[0])["retrieval"] == "hybrid"
    monkeypatch.setattr(kb.local_ai, "embed", lambda inputs: [])
    with pytest.raises(ValueError):
        kb.build_index(semantic=True)
    with closing(kb.connect()) as conn:
        assert conn.execute("select count(*) from sections where vector is not null").fetchone()[0] == 36


def test_citation_filter_and_conflict_protocol(offline, monkeypatch):
    def mock_conflict(system, user, schema):
        assert (kb.ROOT / "system_prompt.md").read_text() in system
        assert schema is kb.PICK
        context, question = user.removeprefix("Контекст\n").split("\n\nВопрос\n")
        assert question == offline[0]
        sections = json.loads(context)
        return json.dumps({"status": "conflict", "subject": "порядок", "sections": [r["section_id"] for r in sections]})
    monkeypatch.setattr(kb.local_ai, "chat", mock_conflict)
    result = kb.answer(offline[0])
    assert result["mode"] == "qwen" and "Уточните спорный пункт" in result["answer"]

    monkeypatch.setattr(kb.local_ai, "chat", lambda *args, **kwargs: json.dumps({
        "status": "answer", "sections": [999], "subject": "Выдуманная деталь"}))
    result = kb.answer(offline[0])
    assert result["mode"] == "excerpts" and "Выдуманная" not in result["answer"]


def test_conflicting_upload_limits(offline, tmp_path, monkeypatch):
    copy = tmp_path / "changed"
    shutil.copytree(kb.ROOT / "knowledge_base", copy / "knowledge_base")
    shutil.copy(kb.ROOT / "system_prompt.md", copy / "system_prompt.md")
    path = copy / "knowledge_base" / "07_attachments.md"
    path.write_text(path.read_text().replace("## Формат,", "Максимальный размер файла 20 МБ.\n\n## Формат,"))
    monkeypatch.setattr(kb, "ROOT", copy)
    result = kb.answer("Как добавить фото плёнки и каков максимальный размер файла?")
    assert "Сверьте значение" in result["answer"]
    assert {"Как добавить снимок", "Формат, размер и разрешение снимка"} <= {s["section"] for s in result["sources"]}



def test_questions_through_authenticated_api(offline, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from clinic import db, main

    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(main, "DATA", tmp_path)
    with TestClient(main.app, headers={"X-Cabinet": "1"}) as client:
        assert client.post("/api/help", json={"question": offline[0]}).status_code == 401
        with db.database(True) as connection:
            connection.execute("INSERT INTO doctor VALUES(1,?,?)", ("doctor", db.password_hash("test-only-pass")))
        assert client.post("/api/login", json={"login": "doctor", "password": "test-only-pass"}).status_code == 200
        with db.database() as connection:
            before = list(connection.iterdump())
        page = client.get("/help")
        assert page.status_code == 200 and "Анатомия постоянных зубов" in page.text
        assert 'href="https://doi.org/10.1186/s12903-019-0710-z"' in page.text
        for question, (docs, expected) in zip(offline, CASES, strict=True):
            response = client.post("/api/help", json={"question": question})
            assert response.status_code == 200
            result = response.json()
            assert {s["id"] for s in result["sources"]} == docs
            assert all(fragment in result["answer"] for fragment in expected)
        for question, doc, phrase in EXTRA_CASES:
            result = client.post("/api/help", json={"question": question}).json()
            assert doc in {source["id"] for source in result["sources"]}
            assert phrase in result["answer"]
        with db.database() as connection:
            assert before == list(connection.iterdump())


@pytest.mark.skipif(os.environ.get("DENTAL_LIVE_RAG") != "1",
                    reason="Требует локальных моделей BGE-M3 и Qwen в Ollama")
def test_live_rag(tmp_path, monkeypatch):
    """Opt-in integration run with installed models, measured through the protected API."""
    from time import monotonic
    from fastapi.testclient import TestClient
    from clinic import db, main

    for module in (kb, db, main):
        monkeypatch.setattr(module, "DATA", tmp_path)
    assert kb.build_index(semantic=True)["semantic"]
    questions = re.findall(r"^## Вопрос\n\n(.*)", (kb.ROOT / "test_input.md").read_text(), re.M)
    failures = []
    with TestClient(main.app, headers={"X-Cabinet": "1"}) as client:
        with db.database(True) as connection:
            connection.execute("INSERT INTO doctor VALUES(1,?,?)", ("doctor", db.password_hash("test-only-pass")))
        assert client.post("/api/login", json={"login": "doctor", "password": "test-only-pass"}).status_code == 200
        for i, (question, (docs, expected)) in enumerate(zip(questions, CASES, strict=True), 1):
            start = monotonic()
            result = client.post("/api/help", json={"question": question}).json()
            seconds = monotonic() - start
            sources = {s["id"] for s in result["sources"]}
            if docs:
                real_inference = result["retrieval"] == "hybrid" and result.get("model_status") in {"answer", "absent", "partial", "conflict"}
            else:
                real_inference = result["mode"] == "no_source"
            ok = real_inference and sources == docs and all(term in result["answer"] for term in expected)
            if not ok:
                failures.append((i, result["answer"]))
            print(f"T{i:02}  {seconds:.1f}s  {result['retrieval']}  {result['mode']}/{result.get('model_status','—')}  "
                  f"{', '.join(sorted(sources)) or '—'}  {'OK' if ok else 'Проверить ответ'}", flush=True)
        for question, doc, phrase in EXTRA_CASES:
            result = client.post("/api/help", json={"question": question}).json()
            assert result["retrieval"] == "hybrid"
            assert doc in {source["id"] for source in result["sources"]}, question
            assert phrase in result["answer"], question
    assert not failures, failures
