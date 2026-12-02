"""Create a local Excel register for the seeded Service Request Console demo."""

import argparse
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

DEFAULT_PATH = Path(__file__).resolve().parents[1] / ".local" / "Defect Register.xlsx"


def create_register(path: Path) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = "Register"
    sheet.append(["Defect ID", "Application", "Reported Environment", "Title",
                  "Steps to Reproduce", "Expected Result", "Actual Result"])
    sheet.append(["DEMO-001", "Service Request Console", "Local",
                  "Finance requests ignore the selected owner",
                  "Open Requests. Select Finance for Team, then Maya for Owner. Leave Status unchanged.",
                  "Only the three Finance requests owned by Maya appear.",
                  "Five Finance requests appear. Two of them belong to Leo."])
    table = Table(displayName="Defects", ref=sheet.dimensions)
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    sheet.add_table(table)
    sheet.freeze_panes = "B2"
    sheet.sheet_view.showGridLines = False
    for idx, width in enumerate((15, 26, 26, 38, 50, 37, 39), 1):
        sheet.column_dimensions[get_column_letter(idx)].width = width
    for cell in sheet[2]:
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    sheet.row_dimensions[2].height = 46

    # Build first, then exclusively create the destination: never replace a user's register.
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(buffer.getvalue())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=DEFAULT_PATH,
                        help="output .xlsx path (default: workbench/.local/Defect Register.xlsx)")
    output = parser.parse_args().path.expanduser()
    try:
        create_register(output)
    except FileExistsError:
        print(f"Existing register not changed: {output}")
    else:
        print(f"Created sample register: {output}")
