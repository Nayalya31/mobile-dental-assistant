import io
import json
import wave

import pytest

from clinic import dictation, local_ai


def draft(text, quadrant=1):
    return dictation.extract(text, quadrant, use_model=False)["rows"]


@pytest.mark.parametrize("number", ["0", "9", "10", "49", "55", "99", "123"])
def test_invalid_fdi(number):
    row, = draft(f"{number} кариес")
    assert not row["tooth"] and row["issue"]


@pytest.mark.parametrize("quadrant", [None, 1, 2, 3, 4])
def test_full_fdi_determines_its_quadrant(quadrant):
    rows = draft("Семнадцатого пломба, 23 кариес", quadrant)
    assert [(r["tooth"], r["quadrant"], r["issue"]) for r in rows] == [("17", 1, ""), ("23", 2, "")]


@pytest.mark.parametrize("quadrant", [1, 2, 3, 4])
def test_relative_positions_and_full_numbers(quadrant):
    for position in range(1, 9):
        row, = draft(f"{position} кариес", quadrant)
        assert (row["tooth"], row["quadrant"], row["issue"]) == (f"{quadrant}{position}", quadrant, "")
    rows = draft("Седьмого пломба, три нет, 32 скол", quadrant)
    assert [(r["tooth"], r["state"], r["issue"]) for r in rows] == [
        (f"{quadrant}7", "пломба", ""), (f"{quadrant}3", "отсутствует", ""), ("32", "скол", "")]


def test_position_requires_quadrant_and_quantities_remain_in_state():
    row, = draft("третий кариес", None)
    assert not row["tooth"] and "укажите квадрант" in row["issue"]
    row, = draft("17 пломба на три поверхности", 2)
    assert (row["tooth"], row["state"], row["issue"]) == ("17", "пломба на три поверхности", "")
    row, = draft("третий или четвёртый кариес", 2)
    assert not row["tooth"] and "Несколько" in row["issue"]


def test_model_quadrant_guess_cannot_override_clear_tooth(monkeypatch):
    proposal = {"rows": [{"tooth":"27", "surface":"", "state":"пломба"},
                         {"tooth":"22", "surface":"", "state":"скол"}]}
    monkeypatch.setattr(local_ai, "chat", lambda *args: json.dumps(proposal))
    result = dictation.extract("седьмой пломба, 32 скол", 2)
    assert [(r["tooth"], r["issue"]) for r in result["rows"]] == [("27", ""), ("32", "")]


@pytest.mark.parametrize(("spoken", "tooth"), [
    ("Семнадцатого", "17"), ("семнадцатому", "17"), ("Одиннадцатый", "11"),
    ("онинадцатый", "11"), ("семнадцатым", "17"), ("сорок третьего", "43"),
    ("Двадцать  четвёртом", "24"), ("17-го", "17"), ("11-й", "11"),
    ("17ого", "17"), ("17 го", "17"),
])
def test_ordinal_ends_at_tooth(spoken, tooth):
    quadrant = int(tooth[0])
    for ending, state in [("", ""), (" зуба, пломба", "пломба")]:
        source = spoken + ending
        row, = draft(source, quadrant)
        assert (row["tooth"], row["state"], row["source"], row["issue"]) == (tooth, state, source, "")


def test_absent_tooth_shorthand():
    rows = draft("28 нет, двадцать седьмого нет кариеса, 26 пломбы нет", 2)
    assert [(r["tooth"], r["state"], r["source"]) for r in rows] == [
        ("28", "отсутствует", "28 нет"),
        ("27", "нет кариеса", "двадцать седьмого нет кариеса"),
        ("26", "пломбы нет", "26 пломбы нет"),
    ]
    assert all(not row["issue"] for row in rows)
    uncertain, = draft("27 или 28 нет", 2)
    assert uncertain["tooth"] == "" and uncertain["issue"]
    assert uncertain["state"] != "отсутствует"


def test_ordinal_in_phrase_with_model(monkeypatch):
    proposed = {"rows": [{"tooth": "17", "surface": "", "state": "го зуба, пломба"}]}
    monkeypatch.setattr(local_ai, "chat", lambda *args: json.dumps(proposed))
    for source in ("У семнадцатого зуба, пломба", "На 17-м зубе, пломба"):
        row, = dictation.extract(source, 1)["rows"]
        assert (row["tooth"], row["state"], row["source"]) == ("17", "пломба", source)


def test_uncertain_and_absent():
    row, = draft("26 или 27, подозрение на пульпит", 2)
    assert row["tooth"] == row["surface"] == ""
    assert row["state"] == "подозрение на пульпит" and row["issue"]
    row, = draft("подозрение на пульпит")
    assert row["tooth"] == "" and row["issue"]
    row, = draft("Шестнадцатый")
    assert row["tooth"] == "16" and row["surface"] == row["state"] == ""


def test_multi_and_conflict():
    rows = draft("Зуб 16, дистальная, пломба, зуб 17 — кариес")
    assert [(r["tooth"], r["surface"], r["state"]) for r in rows] == [
        ("16", "дистальная", "пломба"), ("17", "", "кариес")]
    assert all(r["issue"] for r in draft("16 кариес; 16 пломба"))
    assert draft("16 пломба или коронка")[0]["issue"]


def test_down_retains_source(monkeypatch):
    def unavailable(*args):
        raise local_ai.ModelUnavailable()
    monkeypatch.setattr(local_ai, "chat", unavailable)
    result = dictation.extract("16 кариес не обнаружен", 1)
    assert result["mode"] == "rules" and result["rows"][0]["state"] == "кариес не обнаружен"
    assert result["rows"][0]["source"] == "16 кариес не обнаружен"


@pytest.mark.parametrize("content", ["{}", "не JSON", '{"rows":[]}', '{"rows":[{"tooth":"32","surface":4,"state":"x"}]}'])
def test_invalid_schema(monkeypatch, content):
    monkeypatch.setattr(local_ai, "chat", lambda *args: content)
    assert dictation.extract("16, скол", 1)["mode"] == "rules"


def test_model_cannot_drop_qualifier_or_invent_surface(monkeypatch):
    def generated(system, user, schema):
        assert dictation.SCHEMA == schema
        return json.dumps({"rows": [{"tooth": "17", "surface": "нёбная", "state": "пульпит"}]})
    monkeypatch.setattr(local_ai, "chat", generated)
    row, = dictation.extract("16, подозрение на пульпит", 1)["rows"]
    assert (row["tooth"], row["surface"], row["state"]) == ("16", "", "подозрение на пульпит")


def make_wav(rate=16000, frames=80):
    file = io.BytesIO()
    with wave.open(file, "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(b"\x10\x00" * frames)
    return file.getvalue()


@pytest.mark.parametrize("data", [b"wrong", make_wav(8000), make_wav()[:-4]])
def test_reject_audio(data):
    with pytest.raises(ValueError):
        dictation.transcribe(data)


def test_no_speech_model(monkeypatch, tmp_path):
    monkeypatch.setenv("WHISPER_MODEL", str(tmp_path / "absent.bin"))
    with pytest.raises(local_ai.ModelUnavailable):
        dictation.transcribe(make_wav())


def test_sixty_second_audio_limit(monkeypatch, tmp_path):
    monkeypatch.setenv("WHISPER_MODEL", str(tmp_path / "absent.bin"))
    with pytest.raises(local_ai.ModelUnavailable, match="Весовой файл"):
        dictation.transcribe(make_wav(frames=16000 * 60))
    with pytest.raises(ValueError, match="до 60 секунд"):
        dictation.transcribe(make_wav(frames=16000 * 60 + 1))


def test_silent_recording():
    silent = make_wav()[:-160] + bytes(160)
    with pytest.raises(local_ai.ModelUnavailable, match="тишина"):
        dictation.transcribe(silent)


@pytest.mark.parametrize("url", ["https://clinic.example.com", "http://192.168.1.8:11434", "file:///tmp/model"])
def test_remote_ollama_rejected(monkeypatch, url):
    monkeypatch.setenv("OLLAMA_URL", url)
    with pytest.raises(local_ai.ModelUnavailable):
        local_ai.chat("system", "data")


def test_cloud_alias_rejected_before_chat(monkeypatch):
    paths = []
    def response(path, payload):
        paths.append(path)
        return {"remote_host": "https://example.invalid"}
    monkeypatch.setattr(local_ai, "_post", response)
    with pytest.raises(local_ai.ModelUnavailable):
        local_ai.chat("system", "data")
    assert paths == ["/api/show"]
