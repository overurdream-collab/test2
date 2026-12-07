"""G2 ReaderAgent: deterministic extraction, explicit uncertainty."""
import os

from mcias.ingestion.file_scanner import identify
from mcias.ingestion.parsers import csv_parser, excel_parser, pdf_parser, image_parser

PARSERS = {"csv": csv_parser.parse, "xlsx": excel_parser.parse, "pdf": pdf_parser.parse, "image": image_parser.parse}

def read(data: bytes, filename: str):
    kind = identify(data, filename)
    return read_identified(kind, data)

def read_identified(kind: str, data: bytes):
    if kind == "pdf":
        backend = os.environ.get("MCIAS_PDF_READER", "native")
        if backend == "mdia":
            from mcias.ingestion.mdia_adapter import parse
            return parse(data)
        if backend != "native":
            raise ValueError("unsupported PDF reader")
    return PARSERS[kind](data)
