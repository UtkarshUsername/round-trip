import csv
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from random import Random

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils.cell import coordinate_to_tuple, get_column_letter

from .model import Assessment, Difference

FORMATS = ("xlsx", "csv", "json")
SOURCE_FORMAT = "xlsx"
PROFILES = ("ordinary", "edge-cases")


@dataclass(frozen=True)
class Cell:
    kind: str
    value: str | int | float | bool | None
    bold: bool = False
    number_format: str = "General"


Table = dict[str, dict[str, Cell]]

XLSX_TYPES = {"text": "s", "number": "n", "boolean": "b", "formula": "f"}


def generate(random: Random, profile: str) -> Table:
    cells = {
        "A1": Cell("text", "Reference", bold=True),
        "B1": Cell("text", "Amount", bold=True),
    }
    for row in range(2, random.randint(5, 12)):
        cells[f"A{row}"] = Cell("text", f"item-{random.randrange(10_000):04}")
        cells[f"B{row}"] = Cell("number", random.randint(-99_999, 99_999) / 100)
    if profile == "ordinary":
        return {"Orders": cells}
    cells.update({
        "A2": Cell("text", f"{random.randrange(100):04}"),
        "A3": Cell("text", 'caf\u00e9, "quoted"\nsecond line'),
        "A4": Cell("text", ""),
        "A5": Cell("text", "=literal text"),
        "B2": Cell("number", 2**53 + random.randrange(1, 100, 2), number_format="0"),
        "B3": Cell("formula", "=SUM(1,2)"),
        "B4": Cell("boolean", True),
    })
    return {"Orders": cells, "Notes": {"A1": Cell("text", "Synthetic secondary sheet")}}


def read(path: Path, format_name: str) -> Table:
    if format_name == "json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        return {
            name: {address: Cell(**cell) for address, cell in cells.items()}
            for name, cells in payload["sheets"].items()
        }

    if format_name == "csv":
        with path.open(encoding="utf-8", newline="") as source:
            cells = {
                f"{get_column_letter(column)}{row}": Cell("text", value)
                for row, values in enumerate(csv.reader(source), 1)
                for column, value in enumerate(values, 1)
            }
        return {"Table": cells}

    workbook = openpyxl.load_workbook(path)
    type_names = {value: key for key, value in XLSX_TYPES.items()}
    sheets = {}
    try:
        for sheet in workbook.worksheets:
            cells = {}
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.value is None and cell.data_type != "inlineStr":
                        continue
                    kind = type_names.get(cell.data_type, "text")
                    value = "" if cell.value is None else cell.value
                    cells[cell.coordinate] = Cell(
                        kind, value, bool(cell.font.bold), cell.number_format
                    )
            sheets[sheet.title] = cells
    finally:
        workbook.close()
    return sheets


def write(table: Table, path: Path, format_name: str) -> None:
    if format_name == "json":
        sheets = {
            name: {address: asdict(cell) for address, cell in cells.items()}
            for name, cells in table.items()
        }
        path.write_text(
            json.dumps({"sheets": sheets}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return

    if format_name == "csv":
        cells = next(iter(table.values()))
        positions = {coordinate_to_tuple(address): cell for address, cell in cells.items()}
        last_row = max((row for row, _ in positions), default=0)
        last_column = max((column for _, column in positions), default=0)
        with path.open("w", encoding="utf-8", newline="") as destination:
            writer = csv.writer(destination)
            for row in range(1, last_row + 1):
                writer.writerow([
                    positions[row, column].value if (row, column) in positions else ""
                    for column in range(1, last_column + 1)
                ])
        return

    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name, cells in table.items():
        sheet = workbook.create_sheet(name)
        for address, cell in cells.items():
            target = sheet[address]
            target.value = cell.value
            target.data_type = XLSX_TYPES[cell.kind]
            if cell.bold:
                target.font = Font(bold=True)
            target.number_format = cell.number_format
    workbook.save(path)
    workbook.close()


def compare(
    before: Table, after: Table, target: str, *, flattened: bool = False
) -> list[Difference]:
    differences = []
    # Follow the first sheet through CSV's unnamed table, even after a round trip.
    align_first = target == "csv" or (flattened and list(after) == ["Table"])
    paired = set()
    for index, (name, cells) in enumerate(before.items()):
        after_name = "Table" if index == 0 and align_first else name
        if after_name not in after or after_name in paired:
            assessment = Assessment.EXPECTED if target == "csv" else Assessment.UNEXPECTED
            differences.append(Difference("sheet.removed", name, len(cells), None, assessment))
            continue
        paired.add(after_name)
        if name != after_name:
            differences.append(Difference(
                "sheet.name", name, name, after_name, Assessment.EXPECTED
            ))
        differences.extend(compare_cells(name, cells, after[after_name], target))

    for name in after:
        if name in paired:
            continue
        differences.append(Difference(
            "sheet.added", name, None, len(after[name]), Assessment.UNEXPECTED
        ))
    old_order = list(before)
    new_order = list(after)
    if target != "csv" and set(old_order) == set(new_order) and old_order != new_order:
        differences.append(Difference(
            "sheet.order", "workbook", old_order, new_order, Assessment.UNEXPECTED
        ))
    return differences


def compare_cells(
    sheet: str, before: dict[str, Cell], after: dict[str, Cell], target: str
) -> list[Difference]:
    differences = []
    for address in sorted(before.keys() | after.keys(), key=coordinate_to_tuple):
        location = f"{sheet}!{address}"
        old = before.get(address)
        new = after.get(address)
        if old is None or new is None:
            padding = target == "csv" and old is None and new == Cell("text", "")
            differences.append(Difference(
                "cell.presence", location, asdict(old) if old else None,
                asdict(new) if new else None,
                Assessment.EXPECTED if padding else Assessment.UNEXPECTED,
            ))
            continue
        for field, old_value in asdict(old).items():
            new_value = getattr(new, field)
            if old_value == new_value:
                continue
            assessment = Assessment.UNEXPECTED
            if target == "csv":
                if field != "value" or (old.kind != "text" and str(old_value) == new_value):
                    assessment = Assessment.EXPECTED
            elif target == "xlsx" and field == "value" and old.kind == "number":
                if isinstance(old_value, int) and abs(old_value) > 2**53:
                    assessment = Assessment.EXPECTED
                else:
                    assessment = Assessment.UNCERTAIN
            differences.append(Difference(f"cell.{field}", location, old_value, new_value, assessment))
    return differences


def recipe(table: Table) -> dict:
    return {"sheets": {name: {address: asdict(cell) for address, cell in cells.items()}
                       for name, cells in table.items()}}


def converter(target: str) -> dict:
    if target == "xlsx":
        return {"name": "openpyxl", "version": openpyxl.__version__}
    return {"name": f"Python {target}", "settings": {"encoding": "utf-8"}}
