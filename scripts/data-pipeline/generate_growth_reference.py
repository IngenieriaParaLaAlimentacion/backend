"""Build the WHO growth reference manifest from the official WHO spreadsheets.

Usage:
    python generate_growth_reference.py DIRECTORY

DIRECTORY holds the spreadsheets named in the addresses below, for boys and
girls, saved from the WHO site.
"""

import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

VERSION = "who-2006-2007"
OUTPUT = (
    Path(__file__).resolve().parents[2]
    / "app"
    / "reference_data"
    / "growth"
    / VERSION
    / "reference.json"
)

_CDN = "https://cdn.who.int/media/docs/default-source/child-growth"
_STANDARDS = f"{_CDN}/child-growth-standards/indicators"
_REFERENCE = f"{_CDN}/growth-reference-5-19-years"
_SPREADSHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_SEXES = (("male", "boys"), ("female", "girls"))
# WHO measures length lying down and height standing; they differ by 0.7 cm.
_POSTURE_OFFSET_CM = 0.7


def _band(lower, upper, classification, label, severity, *, includes):
    include_lower, include_upper = includes
    return {
        "lower": lower,
        "upper": upper,
        "include_lower": include_lower,
        "include_upper": include_upper,
        "classification": classification,
        "severity": severity,
        "label": label,
    }


# A value exactly on a z-score line belongs to the less severe category.
_BELOW = (False, False)
_BELOW_NORMAL = (True, False)
_NORMAL = (True, True)
_ABOVE = (False, True)
_ABOVE_ALL = (False, False)


def _deficit_bands(severe, moderate):
    return [
        _band(None, -3, severe[0], severe[1], "critical", includes=_BELOW),
        _band(-3, -2, moderate[0], moderate[1], "high", includes=_BELOW_NORMAL),
    ]


def _open_normal():
    return _band(-2, None, "normal", "Normal", None, includes=(True, False))


_STATURE_BANDS = [
    *_deficit_bands(
        ("severely_stunted", "Baja talla severa"), ("stunted", "Baja talla")
    ),
    _open_normal(),
]
_WEIGHT_BANDS = [
    *_deficit_bands(
        ("severely_low_weight_for_age", "Bajo peso severo"),
        ("low_weight_for_age", "Bajo peso"),
    ),
    _open_normal(),
]
_YOUNG_BMI_BANDS = [
    *_deficit_bands(
        ("severely_wasted", "Severamente emaciado"), ("wasted", "Emaciado")
    ),
    _band(-2, 1, "normal", "Normal", None, includes=_NORMAL),
    _band(
        1,
        2,
        "overweight_risk",
        "Posible riesgo de sobrepeso",
        "medium",
        includes=_ABOVE,
    ),
    _band(2, 3, "overweight", "Sobrepeso", "medium", includes=_ABOVE),
    _band(3, None, "obese", "Obeso", "high", includes=_ABOVE_ALL),
]
_OLDER_BMI_BANDS = [
    *_deficit_bands(("severely_wasted", "Delgadez severa"), ("wasted", "Delgadez")),
    _band(-2, 1, "normal", "Normal", None, includes=_NORMAL),
    _band(1, 2, "overweight", "Sobrepeso", "medium", includes=_ABOVE),
    _band(2, None, "obese", "Obesidad", "high", includes=_ABOVE_ALL),
]

# indicator, months, spreadsheet address per sex, formula, posture, bands
_TABLES = (
    (
        "length_for_age",
        (0, 23),
        f"{_STANDARDS}/length-height-for-age/lhfa_{{sex}}_0-to-2-years_zscores.xlsx",
        "lms",
        "recumbent",
        _STATURE_BANDS,
    ),
    (
        "weight_for_age",
        (0, 23),
        f"{_STANDARDS}/weight-for-age/wfa_{{sex}}_0-to-5-years_zscores.xlsx",
        "lms_extended",
        None,
        _WEIGHT_BANDS,
    ),
    (
        "bmi_for_age",
        (24, 60),
        f"{_STANDARDS}/body-mass-index-for-age/bmi_{{sex}}_2-to-5-years_zscores.xlsx",
        "lms_extended",
        None,
        _YOUNG_BMI_BANDS,
    ),
    (
        "bmi_for_age",
        (61, 228),
        f"{_REFERENCE}/bmi-for-age-(5-19-years)/bmi-{{sex}}-z-who-2007-exp.xlsx",
        "lms_extended",
        None,
        _OLDER_BMI_BANDS,
    ),
    (
        "height_for_age",
        (24, 60),
        f"{_STANDARDS}/length-height-for-age/lhfa_{{sex}}_2-to-5-years_zscores.xlsx",
        "lms",
        "standing",
        _STATURE_BANDS,
    ),
    (
        "height_for_age",
        (61, 228),
        f"{_REFERENCE}/height-for-age-(5-19-years)/hfa-{{sex}}-z-who-2007-exp.xlsx",
        "lms",
        "standing",
        _STATURE_BANDS,
    ),
)


def _read_rows(path: Path) -> list[dict[str, str]]:
    with zipfile.ZipFile(path) as archive:
        shared = [
            "".join(text.text or "" for text in item.iter(f"{_SPREADSHEET}t"))
            for item in ET.fromstring(archive.read("xl/sharedStrings.xml"))
        ]
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    rows = []
    for row in sheet.iter(f"{_SPREADSHEET}row"):
        values = []
        for cell in row.findall(f"{_SPREADSHEET}c"):
            value = cell.findtext(f"{_SPREADSHEET}v")
            if cell.get("t") == "s" and value is not None:
                value = shared[int(value)]
            values.append(value)
        rows.append(values)
    header = [name.strip() for name in rows[0]]
    return [dict(zip(header, values, strict=False)) for values in rows[1:]]


def _reference(directory: Path, table) -> dict:
    indicator, (first, last), address, formula, posture, bands = table
    rows = []
    for sex, name in _SEXES:
        source = directory / address.format(sex=name).rsplit("/", 1)[1]
        selected = [
            {
                "sex": sex,
                "age": int(row["Month"]),
                "lambda": round(float(row["L"]), 5),
                "median": round(float(row["M"]), 5),
                "sigma": round(float(row["S"]), 6),
            }
            for row in _read_rows(source)
            if first <= int(row["Month"]) <= last
        ]
        if [row["age"] for row in selected] != list(range(first, last + 1)):
            raise ValueError(f"{source.name} does not cover months {first}-{last}")
        rows.extend(selected)
    offset = {"recumbent": _POSTURE_OFFSET_CM, "standing": -_POSTURE_OFFSET_CM}
    return {
        "indicator": indicator,
        "source": address.format(sex="{boys,girls}"),
        "first_month": first,
        "last_month": last,
        "formula": formula,
        "stature_method": posture,
        "alternate_method_offset_cm": offset.get(posture),
        "bands": bands,
        "rows": rows,
    }


def _dump(manifest: dict) -> str:
    """Serialize with one reference row per line, so changes stay reviewable."""
    placeholders = {}
    for index, reference in enumerate(manifest["references"]):
        key = f"__rows_{index}__"
        placeholders[key] = ",\n".join(
            " " * 8 + json.dumps(row) for row in reference["rows"]
        )
        reference["rows"] = key
    text = json.dumps(manifest, indent=2, ensure_ascii=False)
    for key, rows in placeholders.items():
        text = text.replace(f'"{key}"', f"[\n{rows}\n      ]")
    return text + "\n"


def build(directory: Path) -> None:
    """Write the manifest from the saved spreadsheets."""
    manifest = {
        "schema_version": 1,
        "version": VERSION,
        "pediatric_max_month": 228,
        "references": [_reference(directory, table) for table in _TABLES],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(_dump(manifest), encoding="utf-8")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
