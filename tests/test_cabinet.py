import io
import json
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from clinic import db, knowledge, main, manage


@pytest.fixture
def cabinet(tmp_path, monkeypatch):
    for module in (db, main, knowledge, manage):
        monkeypatch.setattr(module, "DATA", tmp_path)
    monkeypatch.setattr(manage, "ROOT", tmp_path)
    with TestClient(main.app, headers={"X-Cabinet":"1"}) as client:
        with db.database(True) as conn:
            conn.execute("INSERT INTO doctor VALUES(1,'doctor',?)", (db.password_hash("test-password"),))
        yield client


def signin(client):
    assert client.post("/api/login", json={"login":"doctor","password":"test-password"}).is_success


def create(client):
    card = client.post("/api/patients",json={"name":"Учебная Анна","number":"У-1"}).json()["url"]
    return client.post("/api"+card+"/visits",json={"day":"2026-11-20"}).json()["url"]


def test_visit_and_print(cabinet):
    c=cabinet
    assert c.get("/").status_code==401
    assert c.post("/api/login",json={"login":"doctor","password":"bad"}).status_code==401
    signin(c)
    visit=create(c)
    assert "Учебная Анна" in c.get("/",params={"q":"уЧеБ"}).text
    assert "Учебная Анна" not in c.get("/",params={"q":"другой номер"}).text
    assert c.get(visit+"/print").status_code==409
    assert "Здесь появятся подтверждённые" in c.get("/patients/1").text
    url="/api"+visit
    payload={"revision":0,"rows":[{"tooth":"16","state":"подозрение на пульпит"}],"notes":{"complaints":"Со слов пациента","comment":"Учебный пример."}}
    assert c.post(url+"/draft",json=payload).json()["revision"]==1
    assert c.post(url+"/confirm",json=payload).status_code==409
    payload["revision"]=1
    for _ in range(2):
        assert c.post(url+"/confirm",json=payload).json()["revision"]==2
    assert c.post(url+"/draft",json=payload).status_code==409
    assert "Черновики" not in c.get("/patients/1").text
    directory = c.get("/").text
    assert "20.11.2026" in directory and "2026-11-20" not in directory
    printed=c.get(visit+"/print")
    assert printed.status_code==200
    for value in ("подозрение на пульпит","Учебный пример.","У-1","20.11.2026"):
        assert value in printed.text
    assert "Лечение" not in printed.text
    with db.database() as conn:
        assert conn.execute("SELECT count(*) FROM visit").fetchone()[0]==1
    cookie=c.cookies.get(main.COOKIE)
    c.post("/api/logout")
    c.cookies.set(main.COOKIE,cookie)
    assert c.get(visit+"/print").status_code==401


def test_visit_rows_follow_clockwise_order_for_new_and_saved_visits(cabinet):
    signin(cabinet)
    visit = create(cabinet)
    entered = ["11", "48", "31", "28", "18", "41", "38", "21"]
    expected = ["18", "11", "21", "28", "38", "31", "41", "48"]
    payload = {"revision": 0, "rows": [{"tooth": tooth, "state": "пломба"} for tooth in entered], "notes": {}}
    confirm_url = "/api" + visit + "/confirm"
    assert cabinet.post(confirm_url, json=payload).is_success
    with db.database(True) as conn:
        visit_id = int(visit.rsplit("/", 1)[1])
        stored, = conn.execute("SELECT teeth FROM visit WHERE id=?", (visit_id,)).fetchone()
        rows = json.loads(stored)
        assert [row["tooth"] for row in rows] == expected
        old_order = ["18", "11", "21", "28", "48", "41", "31", "38"]
        by_tooth = {row["tooth"]: row for row in rows}
        conn.execute("UPDATE visit SET teeth=? WHERE id=?", (json.dumps([by_tooth[t] for t in old_order]), visit_id))

    # Old records render correctly without changing their original stored order.
    page = cabinet.get(visit)
    assert re.findall(r'class="stored"[^>]+&#34;tooth&#34;: &#34;(\d+)', page.text) == expected
    printed = cabinet.get(visit + "/print")
    assert re.findall(r'<p class="print-row"><strong>(\d+)</strong>', printed.text) == expected
    assert cabinet.post(confirm_url, json=payload).json()["revision"] == 1


@pytest.mark.parametrize("rows", [
    [{"tooth":"19"}], [{"tooth":""}],
    [{"tooth":"16","issue":"Уточните"}], [{"tooth":"16","state":"кариес"},{"tooth":"16","state":"скол"}]
])
def test_invalid_confirmation(cabinet,rows):
    signin(cabinet)
    url="/api"+create(cabinet)
    assert cabinet.post(url+"/confirm",json={"revision":0,"rows":rows,"notes":{}}).status_code==422
    assert cabinet.get(url[4:]+"/print").status_code==409


def test_legacy_draft_quadrant_warning(cabinet):
    signin(cabinet)
    visit = create(cabinet)
    old = {"tooth":"23", "quadrant":1, "state":"кариес", "issue":"Номер относится к другому квадранту."}
    with db.database(True) as conn:
        conn.execute("UPDATE visit SET teeth=? WHERE id=?", (json.dumps([old]), int(visit.split("/")[-1])))
    assert old["issue"] not in cabinet.get(visit).text
    entry, = cabinet.get("/api/patients/1/teeth/23").json()
    row, = entry["rows"]
    assert (row["quadrant"], row["issue"]) == (2, "")
    body = {"revision":0, "rows":[{**old, "issue":old["issue"] + " Уточните поверхность."}], "notes":{}}
    assert cabinet.post("/api"+visit+"/confirm", json=body).status_code == 422
    body["rows"] = [old]
    assert cabinet.post("/api"+visit+"/confirm", json=body).is_success
    assert "кариес" in cabinet.get(visit+"/print").text


def test_files_backup_and_access(cabinet,tmp_path):
    c=cabinet; signin(c); visit=create(c)
    url="/api"+visit+"/images"
    with io.BytesIO() as buffer:
        Image.new("RGB",(40,20),"#999999").save(buffer,format="PNG")
        raw=buffer.getvalue()
    assert c.post(url+"?revision=0",content=b"not an image").status_code==422
    assert c.post(url+"?revision=0",content=b"0"*(main.PHOTO_LIMIT+1)).status_code==413
    assert c.post(url+"?revision=0&tooth=59",content=raw).status_code==422
    photo=c.post(url+"?revision=0&tooth=26",content=raw).json()
    assert photo["tooth"]=="26" and photo["revision"]==1
    picture=f"{visit}/images/{photo['id']}"
    assert c.get(picture).content==raw
    assert c.post(url+"?revision=0",content=raw).status_code==409
    other=c.post("/api/patients/1/visits",json={"day":"2026-11-21"}).json()["url"]
    assert c.get(f"{other}/images/{photo['id']}").status_code==404
    assert c.post("/api"+visit+"/confirm",json={"revision":1,"rows":[],"notes":{}}).status_code==200
    assert c.post(url+"?revision=2",content=raw).status_code==409
    manage.backup()
    copy=next((tmp_path/"backups").glob("cabinet-*"))
    with sqlite3.connect(copy/"cabinet.sqlite3") as saved:
        assert saved.execute("SELECT count(*) FROM session").fetchone()[0]==0
        assert (copy/"images"/saved.execute("SELECT storage FROM attachment").fetchone()[0]).read_bytes()==raw
    c.post("/api/logout")
    assert c.get(picture).status_code==401 and c.get(visit).status_code==401
    assert c.post(url+"?revision=1",content=raw).status_code==401


def test_delete_draft_and_confirmed_images(cabinet, tmp_path):
    c = cabinet
    assert c.delete("/api/visits/1", params={"revision": 0}).status_code == 401
    signin(c)
    confirmed = create(c)
    draft = c.post("/api/patients/1/visits", json={"day": "2026-11-21"}).json()["url"]
    with io.BytesIO() as buffer:
        Image.new("RGB", (4, 4)).save(buffer, format="PNG")
        raw = buffer.getvalue()

    def upload(visit, tooth, revision):
        response = c.post("/api" + visit + "/images", params={"tooth": tooth, "revision": revision}, content=raw)
        assert response.is_success
        return f"{visit}/images/{response.json()['id']}"

    keep = upload(confirmed, "", 0)
    remove = upload(confirmed, "26", 1)
    first_draft_photo = upload(draft, "18", 0)
    second_draft_photo = upload(draft, "", 1)
    assert c.delete("/api" + first_draft_photo, params={"revision": 2}).status_code == 409
    record = {"revision": 2, "rows": [{"tooth": "16", "state": "пломба"}], "notes": {"comment": "Учебная запись"}}
    assert c.post("/api" + confirmed + "/confirm", json=record).is_success
    assert c.delete("/api" + confirmed, params={"revision": 3}).status_code == 409
    assert c.delete("/api" + draft, params={"revision": 2}, headers={"X-Cabinet": ""}).status_code == 403
    assert c.delete("/api" + draft, params={"revision": 1}).status_code == 409
    assert c.get(draft).is_success and c.get(first_draft_photo).content == raw

    wrong_visit_image = confirmed + "/images/" + first_draft_photo.rsplit("/", 1)[1]
    assert c.delete("/api" + wrong_visit_image, params={"revision": 3}).status_code == 404
    assert c.delete("/api" + remove, params={"revision": 2}).status_code == 409
    assert c.delete("/api" + remove, params={"revision": 3}).json() == {"revision": 4}
    assert c.get(remove).status_code == 404
    assert c.get(keep).content == raw
    assert c.get("/api/patients/1/teeth/26").json() == []
    printed = c.get(confirmed + "/print")
    assert printed.is_success and "пломба" in printed.text and "Учебная запись" in printed.text

    assert c.delete("/api" + draft, params={"revision": 2}).json() == {"url": "/patients/1"}
    assert c.get(draft).status_code == 404
    assert c.get(first_draft_photo).status_code == 404 and c.get(second_draft_photo).status_code == 404
    assert c.get("/api/patients/1/teeth/18").json() == []
    assert len(list((tmp_path / "images").iterdir())) == 1
    replacement = c.post("/api/patients/1/visits", json={"day": "2026-11-21"}).json()["url"]
    assert replacement != draft and c.get(draft).status_code == 404


def test_pending_image_cleanup_can_retry_after_file_error(cabinet, tmp_path, monkeypatch):
    signin(cabinet)
    visit = create(cabinet)
    with io.BytesIO() as buffer:
        Image.new("RGB", (4, 4)).save(buffer, format="PNG")
        result = cabinet.post("/api" + visit + "/images", params={"revision": 0}, content=buffer.getvalue())
    assert result.is_success
    image = f"{visit}/images/{result.json()['id']}"
    stored, = (tmp_path / "images").iterdir()
    assert cabinet.post("/api" + visit + "/confirm", json={"revision": 1, "rows": [], "notes": {}}).is_success

    def busy_file(path, *, missing_ok=False):
        assert path == stored and missing_ok
        raise PermissionError("simulated unlink failure")

    with monkeypatch.context() as patch:
        patch.setattr(type(stored), "unlink", busy_file)
        assert cabinet.delete("/api" + image, params={"revision": 2}).is_success
    assert cabinet.get(image).status_code == 404 and stored.exists()
    assert cabinet.get(visit).is_success
    main.cleanup_deleted_images()
    assert not stored.exists()
    with db.database() as conn:
        assert conn.execute("SELECT 1 FROM image_cleanup").fetchone() is None


def test_model_speech_failure_and_csrf(cabinet,monkeypatch):
    from clinic import dictation
    from clinic.local_ai import ModelUnavailable
    c=cabinet; signin(c); url="/api"+create(c)
    def unavailable(*args):
        raise ModelUnavailable("Локальная модель недоступна.")
    monkeypatch.setattr(dictation,"transcribe",unavailable)
    assert c.post(url+"/transcribe",content=b"audio").status_code==503
    assert c.post(url+"/extract",json={"text":"...","quadrant":1}).status_code==422
    assert c.post("/api/patients",json={"number":"1","name":"x"},headers={"X-Cabinet":""}).status_code==403
    for path in ("/local/cabinet.sqlite3","/.env","/local/knowledge.sqlite3"):
        assert c.get(path).status_code==404


def test_mobile_native_login(cabinet):
    cabinet.headers.pop("X-Cabinet")
    origin = {"Origin": "http://testserver"}
    form = {"login": "doctor", "password": "test-password"}
    assert 'method="post" action="/login"' in cabinet.get("/login").text
    wrong = cabinet.post("/login", data={**form, "password": "wrong"}, headers=origin)
    assert wrong.status_code == 401 and "Проверьте имя" in wrong.text
    result = cabinet.post("/login", data=form, headers=origin)
    assert result.url.path == "/" and result.status_code == 200
    assert "Картотека" in result.text
    cabinet.cookies.clear()
    check = cabinet.get("/login?check=1")
    assert check.status_code == 401 and "браузер не сохранил сеанс" in check.text
    assert "того же браузера" in check.text and "Chrome" not in check.text
    assert cabinet.get("/").status_code == 401
    assert cabinet.post("/login", data=form, headers={"Origin": "https://example.com"}).status_code == 403


def test_tooth_history_filters_by_patient_and_tooth(cabinet):
    c = cabinet
    endpoint = "/api/patients/1/teeth/16"
    assert c.get(endpoint).status_code == 401
    signin(c)
    first = create(c)
    rows = [{"tooth": "16", "surface": "жевательная", "state": "пломба"},
            {"tooth": "16", "surface": "нёбная", "state": "скол"},
            {"tooth": "17", "state": "другая запись"}]
    notes = {"comment": "Общий комментарий"}
    assert c.post("/api" + first + "/confirm", json={"revision": 0, "rows": rows, "notes": notes}).is_success
    second = c.post("/api/patients/1/visits", json={"day": "2026-11-21"}).json()["url"]
    other_patient = c.post("/api/patients", json={"name": "Учебный пациент", "number": "У-2"}).json()["url"]
    third = c.post("/api" + other_patient + "/visits", json={"day": "2026-11-22"}).json()["url"]

    with io.BytesIO() as buf:
        Image.new("RGB", (4, 4)).save(buf, format="PNG")
        raw = buf.getvalue()
    def photo(visit, tooth, revision):
        return c.post("/api" + visit + "/images", params={"tooth": tooth, "revision": revision},
                      content=raw).json()["id"]

    target = photo(second, "16", 0)
    photo(second, "", 1)
    photo(second, "17", 2)
    photo(third, "16", 0)

    draft_visit, confirmed = c.get(endpoint).json()
    assert draft_visit["id"] == int(second.split("/")[-1])
    assert draft_visit["status"] == "draft" and draft_visit["rows"] == [] and draft_visit["images"] == [target]
    assert confirmed["status"] == "confirmed" and confirmed["images"] == [] and confirmed["notes"] == notes
    assert [r["surface"] for r in confirmed["rows"]] == ["жевательная", "нёбная"]
    assert c.get("/api/patients/1/teeth/48").json() == []
    assert c.get("/api/patients/999/teeth/16").status_code == 404
    assert c.get("/api/patients/1/teeth/99").status_code == 422
    card = c.get(other_patient)
    assert 'class="marked" aria-haspopup="dialog"' in card.text


def test_clinical_terms_across_editor_help_and_print(cabinet, monkeypatch):
    from clinic import dictation, local_ai

    def offline(*args, **kwargs):
        raise local_ai.ModelUnavailable("offline")

    monkeypatch.setattr(local_ai, "chat", offline)
    monkeypatch.setattr(dictation, "transcribe", lambda wav: "НИПС, АШФИЛ и ФЛОУ")
    signin(cabinet)
    visit = create(cabinet)
    api = "/api" + visit
    spoken = cabinet.post(api + "/transcribe", content=b"test recording").json()
    assert spoken == {"text": "NIPS, AHfil и Flow", "original": "НИПС, АШФИЛ и ФЛОУ"}
    text = "Зуб 16, пломба АШФИЛ, флоу не использован"
    row, = cabinet.post(api + "/extract", json={"text": text, "quadrant": 1}).json()["rows"]
    assert row["source"] == text and row["state"] == "пломба AHfil, Flow не использован"
    row["state"] = "пломба АШФИЛ плюс"
    notes = {"treatment": "МТА, ЭЙР ФЛОУ, НИПС. Флоуметрия. Ашфил ЛЦ."}
    body = {"rows": [row], "notes": notes, "revision": 0}
    assert cabinet.post(api + "/draft", json=body).is_success
    assert "MTA, AIRFLOW, NIPS. Флоуметрия. AHfil LC." in cabinet.get(visit).text
    body["revision"] = 1
    assert cabinet.post(api + "/confirm", json=body).is_success
    printed = cabinet.get(visit + "/print").text
    assert "пломба AHfil+" in printed and "MTA, AIRFLOW, NIPS. Флоуметрия. AHfil LC." in printed
    assert text not in printed
    history, = cabinet.get("/api/patients/1/teeth/16").json()
    assert history["rows"][0]["source"] == text
    assert history["rows"][0]["state"] == "пломба AHfil+"
    assert "Справочник сокращений" in cabinet.get("/help").text
    answer = cabinet.post("/api/help", json={"question": "Что означает АШФИЛ?"}).json()
    assert answer["mode"] == "glossary" and "Стеклоиономерный" in answer["answer"]
    nips = cabinet.post("/api/help", json={"question": "Что такое нипс?"}).json()
    assert nips["mode"] == "glossary" and nips["answer"].startswith("NIPS — Аббревиатура производителя материала.")
    assert "латинское написание NIPS" in nips["answer"] and "Расшифровку не подставляют" in nips["answer"]
    assert "Аббревиатура производителя материала" in cabinet.get("/help").text
