"""Build XLSX and JSON exports from reviewed rows."""

from __future__ import annotations

import json
from io import BytesIO
from typing import Any

from openpyxl import Workbook

from app.services.hashes import to_hex

BASE_COLUMNS = [
    "row_index",
    "source_url",
    "platform",
    "media_type",
    "retrieval_status",
    "retrieval_error",
    "group_id",
    "group_name",
    "irrelevant",
    "isFaulty",
    "assignment_source",
    "phash",
    "dhash",
    "ocr_text",
]


def export_row(
    *,
    row_index: int,
    source_url: str,
    platform: str,
    media_type: str,
    retrieval_status: str,
    retrieval_error: str | None,
    group_id: str | None,
    group_name: str | None,
    irrelevant: bool,
    faulty: bool = False,
    assignment_source: str,
    phash: int | None,
    dhash: int | None,
    ocr_text: str | None,
    source_columns: dict[str, str] | None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "row_index": row_index,
        "source_url": source_url,
        "platform": platform,
        "media_type": media_type,
        "retrieval_status": retrieval_status,
        "retrieval_error": retrieval_error,
        "group_id": group_id,
        "group_name": group_name,
        "irrelevant": irrelevant,
        "assignment_source": assignment_source,
        "phash": to_hex(phash),
        "dhash": to_hex(dhash),
        "ocr_text": ocr_text,
    }
    for key, value in (source_columns or {}).items():
        column = key if key not in row else f"source.{key}"
        row[column] = value
    for key in list(row):
        normalized = key.strip().lower().replace(" ", "_").replace("-", "_")
        if normalized in {"isfaulty", "is_faulty"} and key != "isFaulty":
            del row[key]
    row["isFaulty"] = "TRUE" if faulty else "FALSE"
    return row


def rows_to_json(rows: list[dict[str, Any]]) -> bytes:
    return json.dumps(rows, ensure_ascii=False, indent=2).encode("utf-8")


def rows_to_xlsx(rows: list[dict[str, Any]]) -> bytes:
    extra: list[str] = []
    seen = set(BASE_COLUMNS)
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                extra.append(key)
    columns = [*BASE_COLUMNS, *extra]
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("assets")
    sheet.append(columns)
    for row in rows:
        sheet.append([row.get(column) for column in columns])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
