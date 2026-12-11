"""Local glossary shared by the visit editor, dictation and help."""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Term:
    name: str
    aliases: tuple[str, ...]
    meaning: str
    explanation: str
    source: str = ""


AHL = "https://www.ahl.uk.com/ahfil-posterior-restorative-material/p/9"
TERMS = (
    Term("AHfil", ("ашфил", "аш фил", "аш-фил"), "Стеклоиономерный реставрационный материал",
         "Торговое название линейки цементов. Если врач назвал вариант материала, в записи сохраняется его обозначение.", AHL),
    Term("AHfil+", ("ашфил плюс", "ашфил+", "ашфил +", "ahfil плюс", "ahfil +"),
         "Реставрационный стеклоиономерный цемент", "Вариант линейки AHfil для восстановления тканей зуба. Знак «+» входит в название.", AHL),
    Term("AHfil LC", ("ашфил лц", "ашфил лс", "ашфил эл си", "ашфил лси", "ашфил lc"),
         "Light Cured Glass Ionomer Restorative Cement",
         "Светоотверждаемый стеклоиономерный цемент для реставраций. Буквы LC обозначают световое отверждение.",
         "https://nevacert.ru/reestry/med-reestr/rzn-202010510-38507/maket"),
    Term("Flow", ("флоу",), "Flowable composite",
         "В контексте пломбирования так называют текучий композит. Торговую марку и оттенок врач указывает отдельно.",
         "https://www.gc.dental/india/products/operatory/composite-restoratives/g-aenial-universal-flo"),
    Term("AIRFLOW", ("эйр флоу", "эйр-флоу", "эйрфлоу", "аир флоу", "аир-флоу", "air flow", "air-flow"),
         "Система воздушно-порошковой обработки",
         "В записях о профессиональной гигиене обозначает систему EMS для удаления биоплёнки струёй воздуха, воды и порошка.",
         "https://www.ems-dental.com/en-us/products/airflow-max"),
    Term("H-file", ("аш-файл", "аш файл", "ашфайл", "h файл", "h-файл", "h file"), "Hedström file",
         "Файл Хедстрёма — ручной эндодонтический инструмент для механической обработки стенок корневого канала.",
         "https://www.blesktech.ru/products/ash_fayl_pro_endo_25mm_08_vdw/"),
    Term("MTA", ("мта", "эм ти эй"), "Mineral trioxide aggregate",
         "Минеральный триоксидный агрегат — гидравлический цемент, применяемый в эндодонтии.",
         "https://www.aae.org/specialty/bioceramic-usage-in-endodontics/"),
    Term("NIPS", ("нипс",), "Аббревиатура производителя материала",
         "В записи сохраняют латинское написание NIPS. Расшифровку не подставляют."),
)

SPELLINGS = {alias.lower(): term.name for term in TERMS for alias in (term.name, *term.aliases)}
PATTERN = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(s) for s in sorted(SPELLINGS, key=len, reverse=True))
                     + r")(?!\w)", re.I)


def normalize(text):
    return PATTERN.sub(lambda match: SPELLINGS.get(match[0].lower(), match[0]), text)


def definition(question):
    query = re.sub(r"^(?:(?:что (?:такое|означает|значит)|как расшифровывается|расшифруйте|расшифруй)\s+)"
                   r"(?:(?:термин|сокращение|аббревиатур[ау])\s+)?", "", question.strip(), flags=re.I)
    name = SPELLINGS.get(query.strip(' ?.!«»"').lower())
    return next((term for term in TERMS if term.name == name), None)
