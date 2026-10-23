"""Spreadsheet URL extraction."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from openpyxl import load_workbook

from app.core.status import AssignmentSource, RetrievalStatus
from app.retrieval.platform import detect_platform

PREFERRED_URL_HEADER = "creative_url_supplier"
PREFERRED_BRAND_HEADER = "brand"
URL_HEADERS = {
    PREFERRED_URL_HEADER,
    "url",
    "urls",
    "link",
    "links",
    "media_url",
    "media_link",
    "creative_url",
    "source_url",
    "video_url",
    "image_url",
    "asset_url",
}


@dataclass
class ParsedAsset:
    row_index: int
    source_url: str
    platform: str
    retrieval_status: str
    retrieval_error: str | None
    source_columns: dict[str, str] = field(default_factory=dict)
    faulty: bool = False
    group_name: str | None = None
    assignment_source: str = AssignmentSource.NONE
    irrelevant: bool = False


@dataclass
class ParseResult:
    assets: list[ParsedAsset]
    truncated: bool
    warning: str | None = None


@dataclass(frozen=True)
class TablePreview:
    headers: list[str]
    url_column: str | None
    brand_column: str | None
    resumes: bool = False


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


_FAULTY_HEADERS = {"isfaulty", "is_faulty"}
_FAULTY_VALUES = {"true", "1", "1.0", "yes", "y", "t", "x", "✓", "fault", "faulty"}
_TRUE_VALUES = {"true", "1", "1.0", "yes", "y", "t"}


def columns_mark_faulty(columns: dict[str, str]) -> bool:
    """A spreadsheet isFaulty / is_faulty cell can start a creative already marked."""
    for key, value in columns.items():
        normalized = key.strip().lower().replace(" ", "_").replace("-", "_")
        if normalized in _FAULTY_HEADERS and value.strip().lower() in _FAULTY_VALUES:
            return True
    return False


def _looks_like_url(value: str) -> bool:
    lowered = value.lower()
    return lowered.startswith("http://") or lowered.startswith("https://")


def _normalize_header(value: str) -> str:
    return value.strip().lower().replace(" ", "_")


def _rows_from_csv(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("latin-1", errors="replace")
    return [row for row in csv.reader(text.splitlines()) if any(cell.strip() for cell in row)]


def _rows_from_json(path: Path) -> list[list[str]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError("Could not read the JSON file") from exc
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        raise ValueError("JSON export must be a list of rows")
    records = [row for row in payload if isinstance(row, dict)]
    headers: list[str] = []
    seen: set[str] = set()
    for record in records:
        for key in record:
            name = str(key)
            if name not in seen:
                seen.add(name)
                headers.append(name)
    if not headers:
        return []
    table = [headers]
    for record in records:
        table.append([_cell(record.get(header)) for header in headers])
    return table


def _rows_from_xlsx(path: Path) -> list[list[str]]:
    workbook = load_workbook(path, read_only=True, data_only=False)
    try:
        sheet = workbook.active
        if sheet is None:
            return []
        rows: list[list[str]] = []
        for row in sheet.iter_rows(values_only=True):
            values = [_cell(value) for value in row]
            if any(values):
                rows.append(values)
        return rows
    finally:
        workbook.close()


def _first_row(path: Path) -> list[str]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        raw = path.read_bytes()
        text = None
        for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = raw.decode("latin-1", errors="replace")
        for row in csv.reader(text.splitlines()):
            if any(cell.strip() for cell in row):
                return row
        return []
    if suffix in {".xlsx", ".xlsm"}:
        workbook = load_workbook(path, read_only=True, data_only=False)
        try:
            sheet = workbook.active
            if sheet is None:
                return []
            for row in sheet.iter_rows(values_only=True):
                values = [_cell(value) for value in row]
                if any(values):
                    return values
            return []
        finally:
            workbook.close()
    if suffix == ".json":
        table = _rows_from_json(path)
        return table[0] if table else []
    raise ValueError("Upload must be a .csv, .xlsx, or .json file")


def _split_header(rows: list[list[str]]) -> tuple[list[str], list[list[str]]]:
    if not rows:
        return [], []
    first = rows[0]
    header_index = _header_index(first)
    has_header = header_index is not None or not any(_looks_like_url(cell) for cell in first)
    if not has_header:
        return [], rows
    return first, rows[1:]


def preview_table(path: Path) -> TablePreview:
    row = _first_row(path)
    headers, _data = _split_header([row] if row else [])
    names = _header_names(headers)
    return TablePreview(
        headers=names,
        url_column=suggest_url_header(headers),
        brand_column=suggest_brand_header(headers),
        resumes=is_review_export(names),
    )


def read_table(path: Path) -> list[list[str]]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _rows_from_csv(path)
    if suffix in {".xlsx", ".xlsm"}:
        return _rows_from_xlsx(path)
    if suffix == ".json":
        return _rows_from_json(path)
    raise ValueError("Upload must be a .csv, .xlsx, or .json file")


def _column_index(headers: list[str], name: str) -> int | None:
    target = _normalize_header(name)
    if not target:
        return None
    for index, header in enumerate(headers):
        if _normalize_header(header) == target:
            return index
    return None


def columns_match(left: str | None, right: str | None) -> bool:
    if not left or not right:
        return False
    return _normalize_header(left) == _normalize_header(right)


def assign_column(source_columns: dict[str, str], column: str, value: str) -> dict[str, str]:
    """Return a copy with the named column set, matching headers case-insensitively."""
    updated = dict(source_columns)
    target = _normalize_header(column)
    for key in updated:
        if _normalize_header(key) == target:
            updated[key] = value
            return updated
    updated[column] = value
    return updated


def column_value(source_columns: dict[str, str], column: str | None) -> str:
    if not column:
        return ""
    target = _normalize_header(column)
    for key, value in source_columns.items():
        if _normalize_header(key) == target:
            return str(value).strip()
    return ""


def _header_index(headers: list[str]) -> int | None:
    preferred = _column_index(headers, PREFERRED_URL_HEADER)
    if preferred is not None:
        return preferred
    for index, header in enumerate(headers):
        if _normalize_header(header) in URL_HEADERS:
            return index
    return None


def _header_names(headers: list[str]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for header in headers:
        name = header.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def suggest_url_header(headers: list[str]) -> str | None:
    index = _header_index(headers)
    if index is None:
        return None
    name = headers[index].strip()
    return name or None


def is_review_export(headers: list[str]) -> bool:
    """A Yami export carries the original columns plus the review fields."""
    keys = {_normalize_header(header) for header in headers}
    if "source_url" not in keys or "group_name" not in keys:
        return False
    return bool(keys & {"isfaulty", "is_faulty", "assignment_source"})


def restored_membership(columns: dict[str, str], *, review: bool) -> tuple[str | None, str, bool]:
    """Return the saved group name, assignment, and irrelevant flag.

    A named group is kept and marked manual so a later auto-group pass leaves it
    alone. A blank group that was manual stays loose and manual. Other rows stay
    unset. Files that are not a Yami export ignore these columns.
    """
    if not review:
        return None, AssignmentSource.NONE, False
    irrelevant = column_value(columns, "irrelevant").strip().lower() in _TRUE_VALUES
    name = column_value(columns, "group_name").strip()[:120]
    source = column_value(columns, "assignment_source").strip().lower()
    if name:
        return name, AssignmentSource.MANUAL, irrelevant
    if source == AssignmentSource.MANUAL:
        return None, AssignmentSource.MANUAL, irrelevant
    return None, AssignmentSource.NONE, irrelevant


def suggest_brand_header(headers: list[str]) -> str | None:
    index = _column_index(headers, PREFERRED_BRAND_HEADER)
    if index is None:
        return None
    name = headers[index].strip()
    return name or None


def _guess_url_column(rows: list[list[str]]) -> int | None:
    sample = rows[:25]
    width = max((len(row) for row in sample), default=0)
    best_index = None
    best_hits = 0
    for index in range(width):
        hits = 0
        for row in sample:
            if index < len(row) and _looks_like_url(row[index]):
                hits += 1
        if hits > best_hits:
            best_hits = hits
            best_index = index
    if best_hits == 0:
        return None
    return best_index


def _validate_url(url: str) -> str | None:
    if len(url) > 4096:
        return "URL is longer than 4096 characters"
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return "URL must be an absolute http(s) address"
    return None


def parse_table(
    path: Path,
    *,
    max_assets: int,
    extra_hosts: set[str],
    url_column: str | None = None,
    brand_column: str | None = None,
) -> ParseResult:
    rows = read_table(path)
    if not rows:
        return ParseResult(assets=[], truncated=False, warning="No rows found")

    headers, data_rows = _split_header(rows)
    if columns_match(url_column, brand_column):
        return ParseResult(assets=[], truncated=False, warning="URL and brand columns must be different")
    if headers and brand_column and _column_index(headers, brand_column) is None:
        return ParseResult(assets=[], truncated=False, warning=f"Brand column {brand_column} was not found")

    if not headers:
        header_index = _guess_url_column(data_rows)
    elif url_column:
        header_index = _column_index(headers, url_column)
        if header_index is None:
            return ParseResult(assets=[], truncated=False, warning=f"URL column {url_column} was not found")
    else:
        header_index = _header_index(headers)
        if header_index is None:
            header_index = _guess_url_column(data_rows)
            if header_index is None:
                return ParseResult(assets=[], truncated=False, warning="No URL column found")

    if header_index is None:
        return ParseResult(assets=[], truncated=False, warning="No URL column found")
    url_index = header_index
    review = is_review_export(headers)

    assets: list[ParsedAsset] = []
    truncated = False
    for offset, row in enumerate(data_rows, start=1):
        if len(assets) >= max_assets:
            truncated = True
            break
        url = row[url_index].strip() if url_index < len(row) else ""
        extras: dict[str, str] = {}
        if headers:
            for index, header in enumerate(headers):
                if index == url_index or not header.strip():
                    continue
                extras[header.strip()] = row[index] if index < len(row) else ""
        if not url:
            continue
        group_name, assignment_source, irrelevant = restored_membership(extras, review=review)
        faulty = columns_mark_faulty(extras)
        problem = _validate_url(url)
        if problem:
            assets.append(
                ParsedAsset(
                    row_index=offset,
                    source_url=url,
                    platform="generic",
                    retrieval_status=RetrievalStatus.UNSUPPORTED,
                    retrieval_error=problem,
                    source_columns=extras,
                    faulty=faulty,
                    group_name=group_name,
                    assignment_source=assignment_source,
                    irrelevant=irrelevant,
                )
            )
            continue
        assets.append(
            ParsedAsset(
                row_index=offset,
                source_url=url,
                platform=detect_platform(url, extra_hosts),
                retrieval_status=RetrievalStatus.PENDING,
                retrieval_error=None,
                source_columns=extras,
                faulty=faulty,
                group_name=group_name,
                assignment_source=assignment_source,
                irrelevant=irrelevant,
            )
        )
    warning = None
    if truncated:
        warning = f"Truncated to the first {max_assets} URLs"
    elif not assets:
        warning = "No URLs found"
    return ParseResult(assets=assets, truncated=truncated, warning=warning)
