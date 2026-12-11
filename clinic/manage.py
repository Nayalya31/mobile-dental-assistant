"""Local account setup, demo records, reference indexing and consistent backups."""
import argparse
import getpass
import json
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from .config import DATA, ROOT
from .db import database, initialize, next_visit_id, password_hash


def account(reset=False):
    with database() as db:
        exists = bool(db.execute("SELECT 1 FROM doctor").fetchone())
    if exists and not reset:
        return
    pw = getpass.getpass("Новый пароль врача (минимум 10 символов): ")
    if not 10 <= len(pw) <= 256 or pw != getpass.getpass("Повторите пароль: "):
        raise SystemExit("Пароль слишком короткий, слишком длинный или не совпал.")
    with database(True) as db:
        if reset:
            db.execute("DELETE FROM session")
        db.execute("INSERT INTO doctor VALUES (1,'doctor',?) ON CONFLICT(id) DO UPDATE SET password=excluded.password",
                   (password_hash(pw),))
    print("Учётная запись doctor готова.")


def demo():
    with database(True) as db:
        if not db.execute("SELECT 1 FROM doctor").fetchone():
            raise SystemExit("Сначала создайте учётную запись.")
        for num, name in [("УЧ-001", "Соколова Анна · учебная"), ("УЧ-002", "Белов Илья · учебная")]:
            added = db.execute("INSERT OR IGNORE INTO patient(doctor_id,number,name) VALUES(1,?,?)", (num, name))
            if added.rowcount:
                teeth = [{"tooth":"16","quadrant":1,"surface":"","state":"пломбированный зуб","issue":"","source":""}]
                db.execute("INSERT INTO visit(id,patient_id,day,status,teeth,notes) VALUES(?,?,?,'confirmed',?,?)",
                           (next_visit_id(db), added.lastrowid, "2026-11-18", json.dumps(teeth),
                            json.dumps({"comment":"Учебный осмотр."})))
    print("Демонстрационные карточки готовы.")


def backup():
    base = ROOT / "backups"
    base.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        dest = Path(tmp) / "cabinet"
        dest.mkdir(mode=0o700)
        # Hold the same writer lock as uploads until image files and database snapshot agree.
        with database(True) as lock, database() as reader:
            target = sqlite3.connect(dest / "cabinet.sqlite3")
            try:
                reader.backup(target)
                target.execute("DELETE FROM session")
                target.commit()
            finally:
                target.close()
            (dest / "images").mkdir()
            for row in lock.execute("SELECT storage FROM attachment"):
                shutil.copy2(DATA / "images" / row[0], dest / "images" / row[0])
        final = base / datetime.now().strftime("cabinet-%Y%m%d-%H%M%S-%f")
        dest.rename(final)
    print(final)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["setup", "password", "demo", "index", "backup"])
    parser.add_argument("--semantic", action="store_true")
    args = parser.parse_args()
    initialize()
    if args.command in ("setup", "password"):
        account(reset=args.command == "password")
    elif args.command == "index":
        from .knowledge import build_index
        print(build_index(semantic=args.semantic))
    elif args.command == "backup":
        backup()
    else:
        demo()


if __name__ == "__main__":
    main()
