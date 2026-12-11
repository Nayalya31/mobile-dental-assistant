import re
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from .config import SECTIONS
from .terminology import normalize

Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)]
FDI = Annotated[str, StringConstraints(pattern=r"^(?:[1-4][1-8])?$")]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Form):
    login: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class Patient(Form):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class VisitDate(Form):
    day: date


def sync_tooth_quadrant(row):
    """Old drafts may still have the dictation selector's quadrant and warning."""
    if not isinstance(row, dict):
        return row
    tooth = row.get("tooth")
    if not isinstance(tooth, str) or not re.fullmatch(r"[1-4][1-8]", tooth):
        return row
    result = {**row, "quadrant": int(tooth[0])}
    old_warning = "Номер относится к другому квадранту."
    if isinstance(row.get("issue"), str) and old_warning in row["issue"]:
        result["issue"] = " ".join(row["issue"].replace(old_warning, "").split())
    return result


class Tooth(Form):
    tooth: FDI = ""
    surface: Short = ""
    state: Short = ""
    issue: Short = ""
    source: str = Field(default="", max_length=6000)
    quadrant: int | None = Field(ge=1, le=4, default=None)

    @model_validator(mode="before")
    @classmethod
    def use_tooth_number(cls, value):
        return sync_tooth_quadrant(value)

    @field_validator("surface", "state", mode="before")
    @classmethod
    def normalize_clinical_field(cls, value):
        return normalize(value) if isinstance(value, str) else value


class Edit(Form):
    revision: int = Field(ge=0)
    rows: list[Tooth] = Field(max_length=160)
    notes: dict[str, str]

    @model_validator(mode="after")
    def known_sections(self):
        if self.notes.keys() - SECTIONS.keys() or any(len(v) > 16000 for v in self.notes.values()):
            raise ValueError("Проверьте разделы и длину записи (до 16 000 символов).")
        self.notes = {key: normalize(value) for key, value in self.notes.items()}
        if any(len(value) > 16000 for value in self.notes.values()):
            raise ValueError("После приведения терминов к латинице раздел превышает 16 000 символов.")
        return self

    def review_error(self, has_image=False):
        seen = {}
        for row in self.rows:
            if row.issue or not row.tooth:
                return "Уточните отмеченные строки перед подтверждением."
            key = (row.tooth, row.surface.casefold())
            if key in seen:
                return f"Проверьте повторную запись для зуба {row.tooth} и одной поверхности."
            seen[key] = row.state
        if not has_image and not self.rows and not any(v.strip() for v in self.notes.values()):
            return "Добавьте снимок, зубную формулу или заполните раздел осмотра."


class Dictation(Form):
    text: str = Field(min_length=1, max_length=2500)
    quadrant: Literal[1, 2, 3, 4] | None = None


class Question(Form):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
