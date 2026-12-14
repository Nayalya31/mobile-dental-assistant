"""Run two-device UI smoke against an isolated loopback cabinet with synthetic files."""
import argparse
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clinic.db import password_hash


def run(base, password, folder, snapshots=None):
    with sync_playwright() as pw:
        desktop = pw.chromium.launch(channel="chrome", args=["--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--autoplay-policy=no-user-gesture-required"])
        mobile = pw.webkit.launch()
        ctx = desktop.new_context(viewport={"width":1280,"height":900})
        phone = mobile.new_context(**pw.devices["iPhone 13"])
        logs=[]
        try:
            page = ctx.new_page()
            page.on("pageerror",lambda err: logs.append(str(err)))
            page.on("console",lambda msg: print("Browser:",msg.text,flush=True) if msg.type in ("error","warning") else None)
            def login(tab):
                tab.goto(base)
                tab.get_by_label("Пароль",exact=True).fill(password)
                tab.get_by_role("button",name="Войти в кабинет").click()
                expect(tab.get_by_role("heading",name="Картотека")).to_be_visible()
            login(page)
            page.get_by_role("button",name="Новая карта").click()
            page.get_by_label("ФИО пациента").fill("Учебная Мария")
            page.get_by_label("Номер бумажной карты").fill("ПР-001")
            page.get_by_role("button",name="Создать карту").click()
            page.wait_for_url("**/patients/*")
            card=page.url
            page.get_by_role("button",name="Начать осмотр").click()
            page.get_by_role("button",name="Открыть черновик").click()
            page.wait_for_url("**/visits/*")
            expect(page.get_by_role("heading",name="Зубная формула")).to_be_visible()
            visit=page.url
            if snapshots: page.screenshot(path=snapshots/"visit-desktop.png")
            transcript=page.get_by_label("Текст диктовки")
            expect(page.locator("#quadrant")).to_have_value("")
            page.locator("#quadrant").select_option("2")
            transcript.fill("восьмой нет, шестой пломба")
            page.get_by_role("button", name="Разобрать текст").click()
            states = page.get_by_label("Состояние", exact=True)
            numbers = page.get_by_label("Зуб FDI", exact=True)
            expect(numbers.nth(0)).to_have_value("26")
            expect(numbers.nth(1)).to_have_value("28")
            expect(states.nth(0)).to_have_value("пломба")
            expect(states.nth(1)).to_have_value("отсутствует")
            page.get_by_role("button", name="Добавить строку вручную").click()
            expect(numbers.last).to_be_focused()
            numbers.last.press_sequentially("27")
            expect(numbers.nth(1)).to_be_focused()
            expect(states.nth(0)).to_have_value("пломба")
            expect(states.nth(2)).to_have_value("отсутствует")
            page.get_by_role("button", name="Зуб 17", exact=True).click()
            expect(page.locator("#quadrant")).to_have_value("2")
            expect(page.get_by_label("Поверхность", exact=True).first).to_be_focused()
            page.get_by_role("button", name="Зуб 27", exact=True).click()
            page.get_by_role("button", name="Добавить запись по этому зубу").click()
            expect(page.get_by_label("Поверхность", exact=True).nth(3)).to_be_focused()
            page.get_by_label("Жалобы", exact=True).fill("Учебная жалоба.")
            save = page.get_by_role("button", name="Сохранить черновик")
            save.click()
            expect(page.locator("#save-status")).to_have_text("Черновик сохранён")
            page.reload()
            assert numbers.evaluate_all("inputs => inputs.map(i => i.value)") == ["17", "26", "27", "27", "28"]
            for quadrant in ("4", "3"):
                page.locator("#quadrant").select_option(quadrant)
                transcript.fill("первый пломба, восьмой нет")
                page.get_by_role("button", name="Разобрать текст").click()
                expect(transcript).to_have_value("")
            assert numbers.evaluate_all("inputs => inputs.map(i => i.value)") == [
                "17", "26", "27", "27", "28", "38", "31", "41", "48"
            ]
            clear = page.get_by_role("button", name="Удалить все строки формулы")
            page.once("dialog", lambda dialog: dialog.dismiss())
            clear.click()
            expect(states).to_have_count(9)
            page.once("dialog", lambda dialog: dialog.accept())
            clear.click()
            expect(states).to_have_count(0)
            expect(clear).to_be_hidden()
            save.click()
            expect(page.locator("#save-status")).to_have_text("Черновик сохранён")
            page.reload()
            expect(states).to_have_count(0)
            expect(page.get_by_label("Жалобы", exact=True)).to_have_value("Учебная жалоба.")
            expect(page.locator("[data-tooth='28']")).not_to_have_class(re.compile("marked"))
            page.locator("#quadrant").select_option("4")
            transcript.fill("Зуб 16, жевательная поверхность, подозрение на пульпит")
            page.get_by_role("button",name="Разобрать текст").click()
            expect(page.get_by_label("Состояние",exact=True)).to_have_value("подозрение на пульпит")
            expect(page.locator("#rows .flag")).to_have_count(0)
            page.get_by_label("Поверхность",exact=True).fill("жевательная")
            page.get_by_label("Жалобы",exact=True).fill("Учебная жалоба.")
            treatment = page.get_by_label("Лечение", exact=True)
            treatment.fill("АШФИЛ плюс, НИПС и флоу")
            page.get_by_role("button", name="Справочник сокращений").click()
            glossary = page.get_by_role("dialog", name="Справочник сокращений")
            search = glossary.get_by_role("searchbox")
            search.fill("ашфил плюс")
            expect(glossary.locator("dt:visible")).to_have_count(1)
            expect(glossary.locator("dt:visible")).to_contain_text("AHfil+")
            search.fill("неизвестноеслово")
            expect(glossary.get_by_role("status")).to_be_visible()
            glossary.get_by_role("button", name="Закрыть").click()
            expect(treatment).to_have_value("AHfil+, NIPS и Flow")
            # Browser microphone refusal, followed by successful recording with a synthetic stream.
            page.evaluate("""() => {window.savedMedia=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
              navigator.mediaDevices.getUserMedia=async()=>{throw new DOMException('denied','NotAllowedError')};}""")
            page.get_by_role("button",name="Диктовать · жалобы").click()
            expect(page.locator("#notice")).to_contain_text("Нет доступа")
            expect(page.get_by_label("Жалобы",exact=True)).to_have_value("Учебная жалоба.")
            page.evaluate("() => { navigator.mediaDevices.getUserMedia = window.savedMedia; }")
            recorder_wavs=[]
            def speech(route):
                recorder_wavs.append(route.request.post_data_buffer or b"")
                route.fulfill(json={"text":"Продиктованный фрагмент."})
            page.get_by_role("button",name="Диктовать · жалобы").click()
            try:
                expect(page.locator("#stop-record")).to_be_visible(timeout=10000)
            except AssertionError:
                print("Voice debug:",page.locator("#notice").text_content(),logs,page.evaluate("({busy:window.micBusy,step:document.querySelector('#rec-status').textContent})"),flush=True)
                raise
            page.route("**/transcribe",speech)
            page.wait_for_timeout(550)
            page.get_by_role("button",name="Закончить запись").click()
            expect(page.get_by_label("Жалобы",exact=True)).to_have_value("Учебная жалоба. Продиктованный фрагмент.")
            expect(page.get_by_label("Анамнез",exact=True)).to_have_value("")
            assert recorder_wavs[0][:4]==b"RIFF" and int.from_bytes(recorder_wavs[0][24:28],"little")==16000
            remove_audio = page.get_by_role("button", name="Удалить аудиозапись")
            page.once("dialog", lambda dialog: dialog.dismiss())
            remove_audio.click()
            expect(page.locator("#playback")).to_be_visible()
            page.once("dialog", lambda dialog: dialog.accept())
            remove_audio.click()
            expect(page.locator("#playback")).to_be_hidden()
            assert page.locator("#playback").get_attribute("src") is None
            expect(page.get_by_label("Жалобы", exact=True)).to_have_value("Учебная жалоба. Продиктованный фрагмент.")
            expect(states).to_have_value("подозрение на пульпит")
            diagnosis = page.get_by_label("Диагноз", exact=True)
            hint = page.locator("#diagnosis-hint")
            for control in (
                "третий класс по Блэку", "третий класс паблессов", "третий класс паблэка",
                "второй класс", "II класс по Блэку",
            ):
                diagnosis.fill(control)
                expect(hint).to_be_hidden()
            diagnosis.fill("Второй класс Поблеса.")
            expect(hint).to_be_visible()
            page.locator("#diagnosis-keep").click()
            expect(diagnosis).to_have_value("Второй класс Поблеса.")
            for ending, choice in (("паблессов", "keep"), ("паблессов", "accept"),
                                   ("паблэка", "keep"), ("паблэка", "accept")):
                diagnosis.fill("")
                phrase = f"второй класс {ending}"
                original = f"Зуб 16, под вопросом: {phrase}."
                diagnosis.fill(original)
                expect(hint).to_be_visible()
                expect(page.locator("#diagnosis-heard")).to_have_text(phrase)
                expect(diagnosis).to_have_value(original)
                page.locator(f"#diagnosis-{choice}").click()
                expected = original if choice == "keep" else "Зуб 16, под вопросом: II класс по Блэку."
                expect(diagnosis).to_have_value(expected)
                expect(hint).to_be_hidden()
            diagnosis.fill("Зуб 16, под вопросом:")
            page.unroute("**/transcribe", speech)
            page.route("**/transcribe", lambda route: route.fulfill(json={"text": "2 класс паблеса."}))
            page.get_by_role("button", name="Диктовать · диагноз").click()
            expect(page.locator("#stop-record")).to_be_visible(timeout=10000)
            page.wait_for_timeout(550)
            page.locator("#stop-record").click()
            expect(hint).to_be_visible()
            expect(diagnosis).to_have_value("Зуб 16, под вопросом: 2 класс паблеса.")
            page.locator("#diagnosis-keep").click()
            expect(hint).to_be_hidden()
            expect(diagnosis).to_have_value("Зуб 16, под вопросом: 2 класс паблеса.")
            diagnosis.fill("")
            diagnosis.fill("Зуб 16, под вопросом: 2 класс паблеса.")
            page.locator("#diagnosis-accept").click()
            expect(diagnosis).to_have_value("Зуб 16, под вопросом: II класс по Блэку.")
            expect(hint).to_be_hidden()

            for control in (
                "ноль три", "ИРОПЗ", "ИРОПЗ = 0,3", "ИРОПЗ 0,35", "ИРОПЗ 0,3–0,5",
                "ИРОПЗ = -0,3", "ИРОПЗ ноль три пять", "ИРОПЗ ноль три сотых",
                "ИРОПЗ ноль целых четыре десятых",
            ):
                diagnosis.fill(control)
                expect(hint).to_be_hidden()
            for phrase in ("ЕРАПС-03", "ИРОПС-03", "ИРОПС-0,3", "ИРОПЗ 0.3"):
                diagnosis.fill(f"Зуб 16, {phrase}.")
                expect(hint).to_be_visible()
                expect(page.locator("#diagnosis-heard")).to_have_text(phrase)
                expect(page.locator("#diagnosis-suggested")).to_have_text("ИРОПЗ = 0,3")
                page.locator("#diagnosis-keep").click()
                expect(diagnosis).to_have_value(f"Зуб 16, {phrase}.")
            diagnosis.fill("Зуб 16: ЕРОПС ноль три; второй класс паблеса; ИРОПС ноль три.")
            page.locator("#diagnosis-keep").click()
            expect(page.locator("#diagnosis-suggested")).to_have_text("II класс по Блэку")
            page.locator("#diagnosis-accept").click()
            expect(page.locator("#diagnosis-heard")).to_have_text("ИРОПС ноль три")
            page.locator("#diagnosis-accept").click()
            expect(hint).to_be_hidden()
            expect(diagnosis).to_have_value("Зуб 16: ЕРОПС ноль три; II класс по Блэку; ИРОПЗ = 0,3.")

            diagnosis_start = "Зуб 16, под вопросом: II класс по Блэку."
            for phrase, action in (
                ("ЕРОПС ноль три", "keep"), ("ЕРОПС ноль три", "accept"),
                ("ИРОПС ноль три", "accept"), ("ИРОПЗ ноль целых три десятых", "accept"),
            ):
                diagnosis.fill(diagnosis_start)
                page.unroute("**/transcribe")
                page.route("**/transcribe", lambda route: route.fulfill(json={"text": phrase + "."}))
                page.get_by_role("button", name="Диктовать · диагноз").click()
                expect(page.locator("#stop-record")).to_be_visible(timeout=10000)
                page.wait_for_timeout(550)
                page.locator("#stop-record").click()
                expect(hint).to_be_visible()
                expect(diagnosis).to_have_value(f"{diagnosis_start} {phrase}.")
                expect(page.locator("#diagnosis-suggested")).to_have_text("ИРОПЗ = 0,3")
                page.locator(f"#diagnosis-{action}").click()
                expect(hint).to_be_hidden()
                expected_fragment = phrase if action == "keep" else "ИРОПЗ = 0,3"
                expect(diagnosis).to_have_value(f"{diagnosis_start} {expected_fragment}.")
            page.get_by_role("button",name="Сохранить черновик").click()
            expect(page.locator("#save-status")).to_have_text("Черновик сохранён")
            # Second independent login, mobile WebKit, authenticated images shared across devices.
            mp=phone.new_page(); mp.on("pageerror",lambda err: logs.append(str(err))); login(mp); mp.goto(visit)
            mp.get_by_role("button", name="Добавить строку вручную").click()
            expect(mp.get_by_label("Диагноз", exact=True)).to_have_value(f"{diagnosis_start} ИРОПЗ = 0,3.")
            mobile_numbers = mp.get_by_label("Зуб FDI", exact=True)
            mobile_numbers.last.press_sequentially("17")
            expect(mobile_numbers.first).to_have_value("17")
            expect(mobile_numbers.first).to_be_focused()
            mp.get_by_role("button", name="Убрать строку").first.click()
            expect(mp.get_by_label("Лечение", exact=True)).to_have_value("AHfil+, NIPS и Flow")
            mp.get_by_role("button", name="Справочник сокращений").click()
            mobile_glossary = mp.get_by_role("dialog", name="Справочник сокращений")
            mobile_glossary.get_by_role("searchbox").fill("NIPS")
            expect(mobile_glossary.locator("dt:visible")).to_have_count(1)
            expect(mobile_glossary.locator("dt:visible")).to_contain_text("NIPS")
            expect(mobile_glossary.locator("#glossary-empty")).to_be_hidden()
            mobile_glossary.get_by_role("button", name="Закрыть").click()
            if snapshots: mp.screenshot(path=snapshots/"visit-mobile.png")
            assert mp.evaluate("document.documentElement.scrollWidth <= innerWidth")
            mp.locator("#choose").set_input_files(ROOT/"demo/panorama.jpg")
            expect(mp.locator("#preview-img")).to_be_visible()
            assert mp.locator("#preview-img").evaluate("i=>getComputedStyle(i).objectFit==='contain'")
            mp.get_by_role("button",name="Отменить",exact=True).click()
            assert mp.locator("#images img").count()==0
            for control,file,number in [("choose","panorama.jpg",""),("camera","film.jpg","16")]:
                mp.locator("#"+control).set_input_files(ROOT/"demo"/file)
                if control=="camera": # replacing the frame before committing creates one attachment
                    mp.locator("#choose").set_input_files(ROOT/"demo/panorama.jpg")
                    mp.locator("#camera").set_input_files(ROOT/"demo"/file)
                mp.locator("#image-tooth").select_option(number)
                mp.wait_for_function("document.querySelector('#preview-img').naturalWidth>0")
                img=mp.locator("#preview-img")
                assert img.evaluate("i=>[i.naturalWidth,i.naturalHeight]")==([1536,2048] if number else [2048,1536])
                mp.get_by_role("button",name="Сохранить снимок").click()
                expect(mp.locator("#preview")).to_be_hidden()
            expect(mp.locator("#images img")).to_have_count(2)
            mp.get_by_label("Состояние",exact=True).fill("Уточняется врачом")
            mp.get_by_role("button", name="Зуб 16", exact=True).click()
            dialog = mp.get_by_role("dialog")
            expect(dialog).to_contain_text("Уточняется врачом")
            expect(dialog.locator("img")).to_have_count(1)
            dialog.get_by_role("button", name="Закрыть").click()
            expect(mp.locator("#rows .tooth-entry")).to_have_count(1)
            mp.get_by_label("Состояние",exact=True).fill("подозрение на пульпит")
            # Stale desktop revision cannot overwrite the mobile attachments.
            page.get_by_role("button",name="Подтвердить осмотр").click()
            expect(page.locator("#notice")).to_contain_text("другом устройстве")
            mp.get_by_role("button",name="Подтвердить осмотр").click()
            expect(mp.get_by_role("heading",name="Осмотр подтверждён")).to_be_visible()
            mp.get_by_role("button", name="Зуб 16", exact=True).click()
            expect(dialog).to_contain_text("подозрение на пульпит")
            expect(dialog.locator("img")).to_have_count(1)
            assert mp.evaluate("document.documentElement.scrollWidth <= innerWidth")
            dialog.get_by_role("button", name="Закрыть").click()
            page.goto(card)
            page.get_by_role("button", name="Зуб 16", exact=True).click()
            history = page.get_by_role("dialog")
            expect(history).to_contain_text("подозрение на пульпит")
            expect(history.locator("img")).to_have_count(1)
            with page.expect_popup() as popup:
                history.locator(".photo").click()
            popup.value.wait_for_load_state()
            assert popup.value.locator("img").evaluate("i=>i.naturalWidth===1536")
            popup.value.close()
            history.get_by_role("button", name="Закрыть").click()
            page.get_by_role("link", name=re.compile("Осмотр № .*Подтверждён")).click()
            for img in page.locator("#images img").all():
                expect(img).to_be_visible()
                assert img.evaluate("i=>i.complete && i.naturalWidth>0")
            page.get_by_role("link",name="Печатная форма").click()
            expect(page.get_by_text("подозрение на пульпит",exact=False).first).to_be_visible()
            expect(page.get_by_text("Учебная жалоба. Продиктованный фрагмент.",exact=True)).to_be_visible()
            if snapshots: page.screenshot(path=snapshots/"visit-print.png")
            page.emulate_media(media="print"); page.pdf(path=folder/"visit.pdf",format="A4")
            assert (folder/"visit.pdf").stat().st_size>1000

            remove_film = mp.get_by_role("button", name="Удалить снимок № 2", exact=True)
            mp.once("dialog", lambda dialog: dialog.dismiss())
            remove_film.click()
            expect(mp.locator("#images img")).to_have_count(2)
            mp.once("dialog", lambda dialog: dialog.accept())
            remove_film.click()
            expect(mp.locator("#images img")).to_have_count(1)
            expect(mp.get_by_role("heading", name="Осмотр подтверждён")).to_be_visible()
            mp.get_by_role("button", name="Зуб 16", exact=True).click()
            expect(dialog).to_contain_text("подозрение на пульпит")
            expect(dialog.locator("img")).to_have_count(0)
            dialog.get_by_role("button", name="Закрыть").click()
            mp.once("dialog", lambda dialog: dialog.accept())
            mp.get_by_role("button", name="Удалить снимок № 1", exact=True).click()
            expect(mp.get_by_text("Вложений нет.", exact=True)).to_be_visible()
            mp.reload()
            expect(mp.locator("#images img")).to_have_count(0)

            page.emulate_media(media="screen")
            page.goto(card)
            page.get_by_role("button", name="Начать осмотр").click()
            page.get_by_role("button", name="Открыть черновик").click()
            page.wait_for_url("**/visits/*")
            discarded_visit = page.url
            expect(page.locator("[data-delete-image]")).to_have_count(0)
            page.goto(card)
            remove_draft = page.get_by_role("button", name=re.compile(r"Удалить черновик осмотра"))
            page.once("dialog", lambda dialog: dialog.dismiss())
            remove_draft.click()
            expect(remove_draft).to_be_visible()
            page.once("dialog", lambda dialog: dialog.accept())
            remove_draft.click()
            expect(page.get_by_role("heading", name="Черновики")).to_have_count(0)
            assert page.request.get(discarded_visit).status == 404
            expect(page.get_by_role("link", name=re.compile("Осмотр № .*Подтверждён"))).to_be_visible()

            assert not logs,logs
            print("PASS · Google Chrome desktop", desktop.version,"· WebKit iPhone 13 emulation", mobile.version)
            print("Card, draft, microphone denial, synthetic WAV, selected field, correction, images across sessions, conflict, confirmation, history, print PDF, draft and image deletion.")
        finally:
            ctx.close(); phone.close(); desktop.close(); mobile.close()


def live_voice(base,password):
    sample=ROOT/"validation/audio/05.wav"
    args=["--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream",
          "--autoplay-policy=no-user-gesture-required",f"--use-file-for-fake-audio-capture={sample}%noloop"]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",args=args)
        try:
            page=browser.new_page();page.goto(base)
            page.get_by_label("Пароль",exact=True).fill(password)
            page.get_by_role("button",name="Войти в кабинет").click()
            page.get_by_role("button",name="Новая карта").click()
            page.get_by_label("ФИО пациента").fill("Учебный пациент")
            page.get_by_label("Номер бумажной карты").fill("У-VOICE")
            page.get_by_role("button",name="Создать карту").click()
            page.get_by_role("button",name="Начать осмотр").click()
            page.get_by_role("button",name="Открыть черновик").click()
            button=page.get_by_role("button",name="Записать формулу")
            button.click(); expect(page.locator("#stop-record")).to_be_visible(timeout=10000)
            page.wait_for_timeout(3000)
            started=time.perf_counter()
            page.locator("#stop-record").click()
            expect(page.get_by_label("Зуб FDI",exact=True)).to_be_visible(timeout=90000)
            elapsed=time.perf_counter()-started
            print("Chrome: время до отображения строк",round(elapsed,2),"с.")
            print("Распознано",page.get_by_label("Зуб FDI",exact=True).input_value(),page.get_by_label("Состояние",exact=True).input_value())
            expect(page.locator("#extract-result")).to_contain_text("Qwen")
            expect(page.get_by_label("Зуб FDI",exact=True)).to_have_value("18")
            expect(page.get_by_label("Состояние",exact=True)).to_have_value(re.compile("отсутствует",re.I))
            page.get_by_label("Состояние",exact=True).fill("отсутствует")
            page.get_by_role("button",name="Подтвердить осмотр").click()
            page.get_by_role("link",name="Печатная форма").click()
            expect(page.get_by_text("отсутствует",exact=False).first).to_be_visible()
        finally:
            browser.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--live-voice",action="store_true")
    parser.add_argument("--snapshots",type=Path)
    args=parser.parse_args()
    if args.snapshots: args.snapshots.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(prefix="dental-ui-") as tmp:
        folder=Path(tmp); data=folder/"local"; data.mkdir()
        env={**os.environ,"DENTAL_DATA":str(data),"OLLAMA_URL":"http://127.0.0.1:1"}
        if args.live_voice: env["OLLAMA_URL"]=os.environ.get("OLLAMA_URL","http://127.0.0.1:11434")
        with sqlite3.connect(data/"cabinet.sqlite3") as db:
            db.executescript((ROOT/"clinic/schema.sql").read_text())
            password=secrets.token_urlsafe(20)
            db.execute("INSERT INTO doctor VALUES(1,'doctor',?)",(password_hash(password),))
        with socket.socket() as s:
            s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        host=f"http://127.0.0.1:{port}"
        server=subprocess.Popen([sys.executable,"-m","uvicorn","clinic.main:app","--host","127.0.0.1","--port",str(port),"--no-access-log"],cwd=ROOT,env=env)
        try:
            for _ in range(100):
                try:
                    if urllib.request.urlopen(host+"/login",timeout=1).status==200: break
                except OSError: time.sleep(.1)
            if args.live_voice: live_voice(host,password)
            else: run(host,password,folder,args.snapshots)
        finally:
            server.terminate();server.wait(timeout=10)


if __name__=="__main__":
    main()
