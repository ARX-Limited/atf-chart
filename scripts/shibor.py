"""Convert licensed CFETS SHIBOR exports to the ATF JSON format (stdlib only)."""
import argparse
from datetime import date
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET
from zipfile import ZipFile

LIMIT = 8_000_000
TENORS = ("1M", "3M", "6M", "1Y")


def read_book(path):
    with ZipFile(path) as book:
        def read(name):
            if book.getinfo(name).file_size > LIMIT:
                raise ValueError(f"Oversized XLSX member: {name}")
            return ET.fromstring(book.read(name))

        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            strings = ["".join(t.text or "" for t in si.findall(".//{*}t"))
                       for si in read("xl/sharedStrings.xml").findall("{*}si")]
        header = None
        output = {}
        for element in read("xl/worksheets/sheet1.xml").findall(".//{*}sheetData/{*}row"):
            cells = {}
            for cell in element.findall("{*}c"):
                col = cell.attrib["r"].rstrip("0123456789")
                val = cell.findtext("{*}v")
                if cell.get("t") == "s" and val is not None:
                    val = strings[int(val)]
                elif cell.get("t") == "inlineStr":
                    val = "".join(t.text or "" for t in cell.findall(".//{*}t"))
                if val is not None:
                    cells[col] = val.strip()
            if header is None:
                by_name = {v.upper(): k for k, v in cells.items()}
                if all(t in by_name for t in TENORS):
                    header = [by_name[t] for t in TENORS]
                continue
            raw = cells.get("A", "")
            try:
                day = date.fromisoformat(raw).isoformat()
            except ValueError:
                continue  # Footer and other non-data rows.
            rates = tuple(float(cells[col]) for col in header)
            if not all(math.isfinite(v) and 0 <= v < 100 for v in rates):
                raise ValueError(f"Invalid rates at {day}")
            if day in output and output[day] != rates:
                raise ValueError(f"Conflicting fixing at {day}")
            output[day] = rates
        if not output:
            raise ValueError("No complete official SHIBOR observations in workbook")
        return output


def combine(books):
    rows = {}
    for book in books:
        for day, rates in read_book(book).items():
            if day in rows and rows[day] != rates:
                raise ValueError(f"Conflicting fixing at {day}")
            rows[day] = rates
    return [[day, *rows[day]] for day in sorted(rows)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("books", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = combine(args.books)
    with NamedTemporaryFile(mode="w", dir=args.output.parent, delete=False) as out:
        json.dump(rows, out, separators=(",", ":"), allow_nan=False)
    Path(out.name).replace(args.output)
    print(f"Converted {len(rows)} fixings, {rows[0][0]} to {rows[-1][0]}.")


if __name__ == "__main__":
    main()
