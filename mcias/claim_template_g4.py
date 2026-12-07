"""Empty workbook for the existing G4 intake contract, with no financial defaults."""
from functools import lru_cache
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from mcias.claim_normalization import FIELDS


@lru_cache(maxsize=2)
def render_claim_template(language: str) -> bytes:
    if language not in {"ar", "en"}:
        raise ValueError("unsupported claim template language")
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "المطالبات" if language == "ar" else "Claims"
    sheet.sheet_view.rightToLeft = language == "ar"
    sheet.freeze_panes = "A2"
    sheet.append(FIELDS)
    for position, cell in enumerate(sheet[1], start=1):
        column = sheet.column_dimensions[get_column_letter(position)]
        column.width = 23
        # Keep opaque identifiers with leading zeros, dates and decimal text
        # unchanged when typed in Excel. G4 still checks every value on import.
        column.number_format = "@"
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="243B53")
    with BytesIO() as output:
        workbook.save(output)
        workbook.close()
        return output.getvalue()
