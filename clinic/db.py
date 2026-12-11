import hashlib
import hmac
import secrets
import sqlite3
from contextlib import contextmanager

from .config import DATA, ROOT


@contextmanager
def database(write=False):
    db = sqlite3.connect(DATA / "cabinet.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.create_function("fold", 1, str.casefold)
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def initialize():
    with database() as db:
        db.executescript((ROOT / "clinic/schema.sql").read_text())
    (DATA / "images").mkdir(mode=0o700, exist_ok=True)


def next_visit_id(db):
    # Keep old visit links from resolving to newly created records after a deletion.
    return db.execute("""
        SELECT max(coalesce(max(id),0), (SELECT last_deleted_id FROM visit_id_floor WHERE id=1)) + 1
        FROM visit
    """).fetchone()[0]


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8,
                         p=1, maxmem=64*1024**2)
    return salt + "." + key.hex()


def verify(password, encoded):
    return hmac.compare_digest(password_hash(password, encoded.split(".")[0]), encoded)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()
