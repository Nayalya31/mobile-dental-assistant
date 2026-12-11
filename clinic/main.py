import io
import json
import logging
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import date
from urllib.parse import parse_qs


from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from . import forms, terminology
from .config import ARCHES, DATA, PHOTO_LIMIT, ROOT, SECTIONS, TOOTH_ORDER
from .db import database, digest, initialize, next_visit_id, verify

COOKIE = "cabinet_session"
TEMPLATES = Jinja2Templates(directory=ROOT / "clinic/templates")
TOOTH_RANK = {tooth: index for index, tooth in enumerate(TOOTH_ORDER)}
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    initialize()
    await run_in_threadpool(cleanup_deleted_images)
    from .knowledge import build_index
    if not (DATA / "knowledge.sqlite3").exists():
        await run_in_threadpool(build_index)
    yield


app = FastAPI(title="Кабинет стоматолога", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "clinic/static"), name="static")


@app.middleware("http")
async def protect(request: Request, call_next):
    native_login = request.method == "POST" and request.url.path == "/login"
    if request.method not in ("GET", "HEAD") and not native_login:
        if request.headers.get("x-cabinet") != "1" or request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail":"Откройте действие в кабинете."}, status_code=403)
    response = await call_next(request)
    response.headers.update({"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff",
        "Referrer-Policy":"same-origin" if request.url.path == "/login" else "no-referrer", "X-Frame-Options":"DENY",
        "Content-Security-Policy":"default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return response


def current(request: Request):
    with database() as db:
        session = db.execute("SELECT doctor_id FROM session WHERE digest=? AND expires>?",
            (digest(request.cookies.get(COOKIE,"")), int(time.time()))).fetchone()
    if not session:
        raise HTTPException(401, "Войдите в кабинет.")
    return session[0]


def render(request, template, **values):
    return TEMPLATES.TemplateResponse(request=request, name=template, context=values)


@app.exception_handler(401)
async def unauthorized(request, exc):
    if "text/html" in request.headers.get("accept","") and not request.url.path.startswith("/api/"):
        return RedirectResponse("/login", status_code=303)
    return JSONResponse({"detail":exc.detail}, status_code=401)


@app.get("/login")
def login_page(request: Request, check: bool = False):
    if request.url.query and not check:
        return RedirectResponse("/login", status_code=303)
    if check:
        try:
            current(request)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            return login_form(request, "Пароль принят, но браузер не сохранил сеанс. Разрешите файлы cookie для этого сайта и откройте адрес кабинета в обычной вкладке того же браузера.", 401)
        return RedirectResponse("/", status_code=303)
    return login_form(request)


def login_form(request, message="", status=200):
    response = render(request, "login.html", native_login=True, error=message)
    response.status_code = status
    return response


@app.post("/login")
async def submit_login(request: Request):
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site")
    expected = str(request.base_url).rstrip("/")
    if site == "cross-site" or not (origin == expected or (origin in (None, "null") and site == "same-origin")):
        return login_form(request, "Откройте страницу входа непосредственно в браузере и повторите вход.", 403)
    if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
        return login_form(request, "Обновите страницу входа и повторите попытку.", 415)
    try:
        raw = await limited_body(request, 8192)
        fields = parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=2, errors="strict")
        if any(len(values) != 1 for values in fields.values()):
            raise ValueError
        data = forms.Login.model_validate({key: values[0] for key, values in fields.items()})
    except ValueError:
        return login_form(request, "Проверьте имя пользователя и пароль.", 400)
    response = RedirectResponse("/login?check=1", status_code=303)
    try:
        await run_in_threadpool(start_session, data, request, response)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        return login_form(request, exc.detail, 401)
    return response


@app.post("/api/login")
def login(data: forms.Login, request: Request, response: Response):
    start_session(data, request, response)
    return {"url":"/"}


def start_session(data: forms.Login, request: Request, response: Response):
    with database() as db:
        doctor = db.execute("SELECT * FROM doctor WHERE login=?", (data.login,)).fetchone()
    if not doctor or not verify(data.password, doctor["password"]):
        raise HTTPException(401, "Проверьте имя пользователя и пароль.")
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with database(True) as db:
        db.execute("DELETE FROM session WHERE expires<=?", (now,))
        db.execute("INSERT INTO session VALUES(?,?,?)", (digest(token), doctor["id"], now+12*3600))
    response.set_cookie(COOKIE, token, max_age=12*3600, httponly=True, secure=request.url.scheme=="https", samesite="strict")


@app.post("/api/logout")
def logout(request: Request, response: Response, doctor=Depends(current)):
    with database(True) as db:
        db.execute("DELETE FROM session WHERE digest=?", (digest(request.cookies[COOKIE]),))
    response.delete_cookie(COOKIE)
    return {"url":"/login"}


def owned_patient(db, patient_id, doctor):
    row = db.execute("SELECT * FROM patient WHERE id=? AND doctor_id=?", (patient_id, doctor)).fetchone()
    if not row:
        raise HTTPException(404, "Карта не найдена.")
    return row


def owned_visit(db, visit_id, doctor):
    row = db.execute("SELECT v.*, p.name, p.number FROM visit v JOIN patient p ON p.id=v.patient_id WHERE v.id=? AND p.doctor_id=?",
                     (visit_id, doctor)).fetchone()
    if not row:
        raise HTTPException(404, "Осмотр не найден.")
    return row


@app.get("/")
def home(request: Request, q: str = Query("", max_length=150), doctor=Depends(current)):
    with database() as db:
        patients = db.execute("""SELECT p.*, count(v.id) visits, max(v.day) latest FROM patient p
          LEFT JOIN visit v ON p.id=v.patient_id AND v.status='confirmed'
          WHERE doctor_id=? AND (instr(fold(name),?) OR instr(fold(number),?))
          GROUP BY p.id ORDER BY fold(name)""", (doctor,q.casefold(),q.casefold())).fetchall()
    return render(request, "home.html", patients=patients, q=q)


@app.post("/api/patients")
def create_patient(data: forms.Patient, doctor=Depends(current)):
    try:
        with database(True) as db:
            row = db.execute("INSERT INTO patient(doctor_id,number,name) VALUES(?,?,?)", (doctor,data.number,data.name))
            return {"url": f"/patients/{row.lastrowid}"}
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Карта с таким номером уже существует.")


@app.get("/patients/{patient_id}")
def patient_page(request: Request, patient_id: int, doctor=Depends(current)):
    with database() as db:
        patient = owned_patient(db, patient_id, doctor)
        visits = db.execute("SELECT id,day,status,revision FROM visit WHERE patient_id=? ORDER BY day DESC,id DESC", (patient_id,)).fetchall()
        marked = {row[0] for row in db.execute("""
            SELECT json_extract(r.value, '$.tooth') FROM visit v, json_each(v.teeth) r
            WHERE v.patient_id=?
            UNION SELECT a.tooth FROM attachment a JOIN visit v ON v.id=a.visit_id
            WHERE v.patient_id=? AND a.tooth != ''
        """, (patient_id, patient_id)) if row[0]}
    return render(request, "patient.html", patient=patient, visits=visits, today=date.today().isoformat(),
                  arches=ARCHES, marked=marked, sections=SECTIONS)


@app.get("/api/patients/{patient_id}/teeth/{tooth}")
def tooth_history(patient_id: int, tooth: forms.FDI, doctor=Depends(current)):
    with database() as db:
        owned_patient(db, patient_id, doctor)
        images = {}
        for image in db.execute("""
            SELECT a.visit_id, a.id FROM attachment a JOIN visit v ON v.id=a.visit_id
            WHERE v.patient_id=? AND a.tooth=? ORDER BY a.id
        """, (patient_id, tooth)):
            images.setdefault(image["visit_id"], []).append(image["id"])
        history = []
        for visit in db.execute("""
            SELECT id,day,status,teeth,notes FROM visit WHERE patient_id=? ORDER BY day DESC,id DESC
        """, (patient_id,)):
            rows = [r for r in visit_rows(visit) if r.get("tooth") == tooth]
            photos = images.get(visit["id"], [])
            if rows or photos:
                history.append(dict(id=visit["id"], day=visit["day"], status=visit["status"],
                                    rows=rows, images=photos, notes=json.loads(visit["notes"])))
    return history


@app.post("/api/patients/{patient_id}/visits")
def new_visit(patient_id: int, data: forms.VisitDate, doctor=Depends(current)):
    with database(True) as db:
        owned_patient(db, patient_id, doctor)
        visit_id = next_visit_id(db)
        db.execute("INSERT INTO visit(id,patient_id,day) VALUES(?,?,?)", (visit_id, patient_id, data.day.isoformat()))
    return {"url":f"/visits/{visit_id}"}


def order_tooth_rows(rows):
    return sorted(rows, key=lambda row: TOOTH_RANK.get(row.get("tooth"), len(TOOTH_RANK)))


def visit_rows(visit):
    rows = json.loads(visit["teeth"])
    if visit["status"] == "draft":
        rows = [forms.sync_tooth_quadrant(row) for row in rows]
    return order_tooth_rows(rows)


def visit_context(db, visit):
    images = db.execute("SELECT id,tooth,mime FROM attachment WHERE visit_id=? ORDER BY id", (visit["id"],)).fetchall()
    return dict(visit=visit, rows=visit_rows(visit), notes=json.loads(visit["notes"]), sections=SECTIONS,
                arches=ARCHES, images=images, editable=visit["status"]=="draft")


@app.get("/visits/{visit_id}")
def visit_page(request: Request, visit_id: int, doctor=Depends(current)):
    with database() as db:
        ctx = visit_context(db, owned_visit(db, visit_id, doctor))
    if ctx["editable"]:
        for item in ctx["rows"]:
            for key in ("surface", "state"):
                item[key] = terminology.normalize(item.get(key, ""))
        ctx["notes"] = {key: terminology.normalize(value) for key, value in ctx["notes"].items()}
    return render(request, "visit.html", **ctx, terms=terminology.TERMS, spellings=terminology.SPELLINGS,
                  tooth_order=TOOTH_ORDER)


def save_visit(visit_id, data, doctor, confirm):
    with database(True) as db:
        row = owned_visit(db, visit_id, doctor)
        rows = order_tooth_rows(item.model_dump() for item in data.rows)
        if row["status"] == "confirmed":
            if confirm and rows == visit_rows(row) and data.notes == json.loads(row["notes"]):
                return {"revision":row["revision"],"url":f"/visits/{visit_id}"}
            raise HTTPException(409, "Визит уже подтверждён. Обновите страницу.")
        if row["revision"] != data.revision:
            raise HTTPException(409, "Запись изменилась на другом устройстве. Скопируйте свои правки и обновите страницу.")
        if confirm:
            has_image = db.execute("SELECT 1 FROM attachment WHERE visit_id=? LIMIT 1", (visit_id,)).fetchone()
            if error := data.review_error(has_image=bool(has_image)):
                raise HTTPException(422, error)
        db.execute("UPDATE visit SET revision=revision+1,status=?,teeth=?,notes=? WHERE id=?",
                   ("confirmed" if confirm else "draft", json.dumps(rows,ensure_ascii=False),
                    json.dumps(data.notes,ensure_ascii=False), visit_id))
        return {"revision":row["revision"]+1,"url":f"/visits/{visit_id}"}


@app.post("/api/visits/{visit_id}/draft")
def draft(visit_id: int, data: forms.Edit, doctor=Depends(current)):
    return save_visit(visit_id, data, doctor, False)


@app.post("/api/visits/{visit_id}/confirm")
def confirm(visit_id: int, data: forms.Edit, doctor=Depends(current)):
    return save_visit(visit_id, data, doctor, True)


@app.delete("/api/visits/{visit_id}")
def delete_draft(visit_id: int, revision: int = Query(ge=0), doctor=Depends(current)):
    with database(True) as db:
        visit = ensure_editable(db, visit_id, doctor)
        if visit["revision"] != revision:
            raise HTTPException(409, "Осмотр изменён на другом устройстве. Обновите страницу.")
        db.execute("INSERT INTO image_cleanup SELECT storage FROM attachment WHERE visit_id=?", (visit_id,))
        db.execute("DELETE FROM attachment WHERE visit_id=?", (visit_id,))
        db.execute("DELETE FROM visit WHERE id=?", (visit_id,))
        db.execute("UPDATE visit_id_floor SET last_deleted_id=max(last_deleted_id,?) WHERE id=1", (visit_id,))
    cleanup_deleted_images()
    return {"url":f"/patients/{visit['patient_id']}"}


@app.get("/visits/{visit_id}/print")
def print_visit(request: Request, visit_id: int, doctor=Depends(current)):
    with database() as db:
        visit = owned_visit(db, visit_id, doctor)
        if visit["status"] != "confirmed":
            raise HTTPException(409, "Сначала подтвердите осмотр.")
        ctx = visit_context(db, visit)
    legend_text = (ROOT / "knowledge_base/04_print_legend.md").read_text()
    legend = {name.strip().casefold():code for code,name in re.findall(r"^\| ([СРП]) \| (.*?) \|", legend_text,re.M)}
    return render(request, "print.html", **ctx, legend=legend)


async def limited_body(request, limit):
    data = bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk)>limit:
            raise HTTPException(413, "Файл превышает допустимый размер.")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "Файл пуст.")
    return bytes(data)


def store_image(raw, visit_id, doctor, tooth, revision):
    try:
        with Image.open(io.BytesIO(raw)) as pic:
            kind = pic.format
            if kind not in ("JPEG","PNG") or pic.width*pic.height > 32_000_000 or getattr(pic,"n_frames",1)!=1:
                raise ValueError()
            pic.verify()
        with Image.open(io.BytesIO(raw)) as pic:
            pic.load()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError):
        raise HTTPException(422, "Выберите целый JPEG или PNG до 32 Мп.")
    mime = "image/jpeg" if kind=="JPEG" else "image/png"
    path = DATA / "images" / (secrets.token_hex(24) + (".jpg" if kind=="JPEG" else ".png"))
    try:
        with database(True) as db:
            current_visit = ensure_editable(db, visit_id, doctor)
            if current_visit["revision"] != revision:
                raise HTTPException(409, "Осмотр изменён на другом устройстве. Обновите страницу.")
            with path.open("xb") as f:
                f.write(raw)
            row = db.execute("INSERT INTO attachment(visit_id,storage,tooth,mime) VALUES(?,?,?,?)",
                             (visit_id,path.name,tooth,mime))
            db.execute("UPDATE visit SET revision=revision+1 WHERE id=?", (visit_id,))
            return {"id":row.lastrowid,"tooth":tooth,"revision":revision+1}
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def ensure_editable(db, visit_id, doctor):
    visit = owned_visit(db, visit_id, doctor)
    if visit["status"] != "draft":
        raise HTTPException(409, "Осмотр уже подтверждён.")
    return visit


@app.post("/api/visits/{visit_id}/images")
async def upload(visit_id: int, request: Request, revision: int = Query(ge=0), tooth: forms.FDI = "", doctor=Depends(current)):
    with database() as db:
        ensure_editable(db, visit_id, doctor)
    raw = await limited_body(request, PHOTO_LIMIT)
    return await run_in_threadpool(store_image, raw, visit_id, doctor, tooth, revision)


def cleanup_deleted_images():
    # The queue is committed with each deletion. Failed unlinks can be retried on startup.
    try:
        with database(True) as db:
            for row in db.execute("SELECT storage FROM image_cleanup").fetchall():
                storage = row["storage"]
                try:
                    (DATA / "images" / storage).unlink(missing_ok=True)
                except OSError:
                    logger.exception("Could not remove a deleted image file")
                    continue
                db.execute("DELETE FROM image_cleanup WHERE storage=?", (storage,))
    except sqlite3.Error:
        logger.exception("Could not process pending image cleanup")


@app.delete("/api/visits/{visit_id}/images/{image_id}")
def delete_image(visit_id: int, image_id: int, revision: int = Query(ge=0), doctor=Depends(current)):
    with database(True) as db:
        visit = owned_visit(db, visit_id, doctor)
        if visit["status"] != "confirmed":
            raise HTTPException(409, "Удаление снимка доступно после подтверждения осмотра.")
        if visit["revision"] != revision:
            raise HTTPException(409, "Осмотр изменён на другом устройстве. Обновите страницу.")
        removed = db.execute(
            "DELETE FROM attachment WHERE id=? AND visit_id=? RETURNING storage", (image_id, visit_id)
        ).fetchone()
        if removed is None:
            raise HTTPException(404, "Снимок не найден.")
        db.execute("INSERT INTO image_cleanup VALUES(?)", (removed["storage"],))
        db.execute("UPDATE visit SET revision=revision+1 WHERE id=?", (visit_id,))
    cleanup_deleted_images()
    return {"revision":revision+1}


@app.get("/visits/{visit_id}/images/{image_id}")
def get_image(visit_id: int, image_id: int, doctor=Depends(current)):
    with database() as db:
        owned_visit(db, visit_id, doctor)
        row = db.execute("SELECT * FROM attachment WHERE id=? AND visit_id=?", (image_id,visit_id)).fetchone()
    if not row:
        raise HTTPException(404, "Снимок не найден.")
    return FileResponse(DATA/"images"/row["storage"],media_type=row["mime"])


@app.post("/api/visits/{visit_id}/extract")
def extract_formula(visit_id: int, data: forms.Dictation, doctor=Depends(current)):
    from .dictation import extract
    with database() as db:
        ensure_editable(db, visit_id, doctor)
    try:
        return extract(data.text,data.quadrant)
    except ValueError:
        raise HTTPException(422, "Введите содержательный фрагмент длиной до 2500 символов.")


@app.post("/api/visits/{visit_id}/transcribe")
async def recognize(visit_id: int, request: Request, doctor=Depends(current)):
    from .dictation import transcribe
    from .local_ai import ModelUnavailable
    with database() as db:
        ensure_editable(db, visit_id, doctor)
    raw = await limited_body(request, 2*1024*1024)
    try:
        original = await run_in_threadpool(transcribe, raw)
        return {"text": terminology.normalize(original), "original": original}
    except ValueError:
        raise HTTPException(422, "Не удалось прочитать запись. Повторите диктовку или введите текст.")
    except ModelUnavailable as exc:
        raise HTTPException(503, str(exc) or "Распознавание недоступно. Продолжите с клавиатуры.")


@app.get("/help")
def help_page(request: Request, doctor=Depends(current)):
    from .knowledge import ANATOMY_DOCS, sections
    anatomy = [(heading, body) for doc, heading, body, _ in sections() if doc in ANATOMY_DOCS]
    return render(request, "help.html", terms=terminology.TERMS, anatomy=anatomy)


@app.post("/api/help")
def help_answer(data: forms.Question, doctor=Depends(current)):
    from .knowledge import answer
    return answer(data.question)
