import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
DATA = Path(os.getenv("DENTAL_DATA") or ROOT / "local").expanduser().resolve()
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
PHOTO_LIMIT = 10 * 1024 * 1024
SECTIONS = {"complaints": "Жалобы", "history": "Анамнез", "diagnosis": "Диагноз",
            "treatment": "Лечение", "comment": "Дополнительный комментарий"}
ARCHES = [[*range(18, 10, -1), *range(21, 29)], [*range(48, 40, -1), *range(31, 39)]]
# The list follows the clockwise traversal taught in the dictation controls.
TOOTH_ORDER = tuple(str(tooth) for tooth in ARCHES[0] + ARCHES[1][::-1])
