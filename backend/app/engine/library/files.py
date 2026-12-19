import asyncio
import csv
import io
import json
import zipfile
from datetime import date, datetime, time
from itertools import islice
from uuid import UUID

from openpyxl import load_workbook
from pydantic import Field, field_validator
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.engine.contracts import Contract, Problem
from app.engine.registry import (
    ArrayOutput,
    ArrayValue,
    NodeContext,
    NodeKind,
    NoValues,
    ObjectOutput,
    OneValue,
    ValueOutput,
)

ROW_LIMIT = 250
COLUMN_LIMIT = 40


def file_ref(value) -> str:
    if not isinstance(value, dict) or not isinstance(value.get("file_id"), str):
        raise Problem("file_required", "Connect a workspace file reference to this node.")
    return value["file_id"]


class FileConfig(Contract):
    file_id: str = Field(
        description="UUID of a file uploaded to this workspace",
        json_schema_extra={"format": "workspace-file"},
    )

    @field_validator("file_id")
    @classmethod
    def uuid(cls, value: str) -> str:
        return str(UUID(value))


class ReaderConfig(Contract):
    limit: int = Field(default=100, ge=1, le=ROW_LIMIT)


class ExcelConfig(ReaderConfig):
    sheet: str | None = Field(
        default=None, max_length=31, description="Leave blank to read the first worksheet"
    )


class PdfReadConfig(Contract):
    pages: int = Field(default=5, ge=1, le=20)


class GenerateConfig(Contract):
    name: str = Field(
        default="output", min_length=1, max_length=60, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _-]*$"
    )


class ReportConfig(GenerateConfig):
    title: str = Field(default="FlowForge Report", min_length=1, max_length=100)


async def upload(config: FileConfig, _inputs: NoValues, context: NodeContext) -> ObjectOutput:
    info, _ = await context.workspace_resources().read(config.file_id)
    return ObjectOutput(value=info)


def rows_from_grid(rows, limit: int):
    raw = next(rows, ())
    if not raw or len(raw) > COLUMN_LIMIT:
        raise Problem("invalid_headers", "Use a header row containing 1 to 40 named columns.")
    headers = [str(value).strip() if value is not None else "" for value in raw]
    if any(not field or len(field) > 128 for field in headers) or len(set(headers)) != len(headers):
        raise Problem("invalid_headers", "Column names must be nonempty and unique.")
    result = []
    for row in islice(rows, limit):
        if len(row) > len(headers):
            raise Problem("invalid_row", "A row has more fields than the header.")
        values = (
            value.isoformat() if isinstance(value, (datetime, date, time)) else value
            for value in row
        )
        result.append(
            dict(zip(headers, values, strict=False))
            | {field: None for field in headers[len(row) :]}
        )
    return result


def trim_excel(rows):
    for row in rows:
        end = len(row)
        while end and row[end - 1] is None:
            end -= 1
        yield row[:end]


async def read_csv(config: ReaderConfig, inputs: OneValue, context: NodeContext) -> ArrayOutput:
    _, content = await context.workspace_resources().read(file_ref(inputs.values[0]))
    try:
        rows = rows_from_grid(
            csv.reader(io.StringIO(content.decode("utf-8-sig")), strict=True), config.limit
        )
    except (UnicodeError, csv.Error) as exc:
        raise Problem("invalid_csv", "Use a UTF-8 CSV with a header row.") from exc
    return ArrayOutput(value=rows)


def excel_rows(content: bytes, config: ExcelConfig):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > 300 or sum(entry.file_size for entry in entries) > 12 * 1024 * 1024:
                raise Problem(
                    "file_expansion_limit", "The workbook exceeds the expanded size or entry limit."
                )
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
        try:
            sheet = book[config.sheet] if config.sheet else book.worksheets[0]
            if sheet.max_column and sheet.max_column > COLUMN_LIMIT:
                raise Problem("invalid_headers", "The worksheet exceeds 40 columns.")
            # Bound dimensions even when an upload supplies a missing or misleading worksheet dimension.
            rows = sheet.iter_rows(
                max_col=sheet.max_column or COLUMN_LIMIT, max_row=config.limit + 1, values_only=True
            )
            return rows_from_grid(trim_excel(rows), config.limit)
        finally:
            book.close()
    except Problem:
        raise
    except Exception as exc:
        raise Problem(
            "invalid_xlsx", "The Excel file or selected worksheet could not be read."
        ) from exc


async def read_excel(config: ExcelConfig, inputs: OneValue, context: NodeContext) -> ArrayOutput:
    _, content = await context.workspace_resources().read(file_ref(inputs.values[0]))
    return ArrayOutput(value=await asyncio.to_thread(excel_rows, content, config))


def pdf_text(content: bytes, pages: int) -> str:
    if len(content) > 2 * 1024 * 1024:
        raise Problem("pdf_size_limit", "PDF extraction is limited to 2 MiB source files.")
    try:
        document = PdfReader(io.BytesIO(content), strict=True)
        if document.is_encrypted:
            raise Problem("pdf_encrypted", "This node requires an unencrypted, text-based PDF.")
        text = []
        size = 0
        for page in islice(document.pages, pages):
            stream = page.get_contents()
            if stream is not None and len(stream.get_data()) > 2 * 1024 * 1024:
                raise Problem(
                    "file_expansion_limit", "A PDF page exceeds the expanded content limit."
                )
            section = page.extract_text() or ""
            size += len(section.encode("utf-8"))
            if size > 80_000:
                raise Problem("payload_limit", "Extracted text exceeds the node output limit.")
            text.append(section)
        return "\n".join(text).strip()
    except Problem:
        raise
    except Exception as exc:
        raise Problem("invalid_pdf", "The PDF could not be read.") from exc


async def extract_pdf(config: PdfReadConfig, inputs: OneValue, context: NodeContext) -> ValueOutput:
    _, content = await context.workspace_resources().read(file_ref(inputs.values[0]))
    return ValueOutput(value=await asyncio.to_thread(pdf_text, content, config.pages))


def csv_cell(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value


async def generate_csv(
    config: GenerateConfig, inputs: ArrayValue, context: NodeContext
) -> ObjectOutput:
    rows = inputs.values[0]
    if not rows or len(rows) > ROW_LIMIT or any(not isinstance(row, dict) for row in rows):
        raise Problem("invalid_rows", "Provide between 1 and 250 JSON objects for the CSV.")
    fields = list(dict.fromkeys(key for row in rows for key in row))
    if not fields or len(fields) > COLUMN_LIMIT:
        raise Problem("invalid_headers", "The CSV requires between 1 and 40 columns.")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow([csv_cell(field) for field in fields])
    writer.writerows([[csv_cell(row.get(field)) for field in fields] for row in rows])
    return ObjectOutput(
        value=await context.workspace_resources().write(
            config.name + ".csv", buffer.getvalue().encode()
        )
    )


async def generate_json(
    config: GenerateConfig, inputs: OneValue, context: NodeContext
) -> ObjectOutput:
    content = json.dumps(inputs.values[0], ensure_ascii=False, indent=2, sort_keys=True).encode()
    return ObjectOutput(
        value=await context.workspace_resources().write(config.name + ".json", content)
    )


def report_bytes(title: str, value) -> bytes:
    from textwrap import wrap

    text = (
        value
        if isinstance(value, str)
        else json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    )
    if len(text) > 24_000:
        raise Problem("report_limit", "PDF reports are limited to 24,000 characters.")
    buffer = io.BytesIO()
    report = canvas.Canvas(buffer, pagesize=A4, pageCompression=1)
    report.setTitle(title)
    report.setFont("Helvetica-Bold", 16)
    report.drawString(48, 790, title[:95])
    report.setFont("Helvetica", 10)
    y = 762
    for line in text.splitlines():
        for part in wrap(line, 88) or [""]:
            if y < 50:
                report.showPage()
                report.setFont("Helvetica", 10)
                y = 790
            report.drawString(48, y, part)
            y -= 14
    report.save()
    return buffer.getvalue()


async def generate_pdf(
    config: ReportConfig, inputs: OneValue, context: NodeContext
) -> ObjectOutput:
    content = await asyncio.to_thread(report_bytes, config.title, inputs.values[0])
    return ObjectOutput(
        value=await context.workspace_resources().write(config.name + ".pdf", content)
    )


FILE_NODES = {
    "file_upload": NodeKind(
        FileConfig,
        NoValues,
        ObjectOutput,
        upload,
        label="File Upload Input",
        category="Files",
        testable=False,
        description="Load the reference for an uploaded workspace file.",
    ),
    "csv_reader": NodeKind(
        ReaderConfig,
        OneValue,
        ArrayOutput,
        read_csv,
        label="CSV Reader",
        testable=False,
        description="Read bounded UTF-8 CSV rows from a file reference.",
    ),
    "excel_reader": NodeKind(
        ExcelConfig,
        OneValue,
        ArrayOutput,
        read_excel,
        label="Excel Reader",
        testable=False,
        description="Read rows of cached values from a selected .xlsx worksheet.",
    ),
    "pdf_extract": NodeKind(
        PdfReadConfig,
        OneValue,
        ValueOutput,
        extract_pdf,
        label="PDF Text Extraction",
        category="Files",
        testable=False,
        description="Extract embedded text from the first pages of an unencrypted PDF.",
    ),
    "csv_generate": NodeKind(
        GenerateConfig,
        ArrayValue,
        ObjectOutput,
        generate_csv,
        label="CSV Generation",
        category="Files",
        testable=False,
        description="Save an array of row objects as a downloadable CSV.",
    ),
    "json_generate": NodeKind(
        GenerateConfig,
        OneValue,
        ObjectOutput,
        generate_json,
        label="JSON Generation",
        category="Files",
        testable=False,
        description="Save the input value as a downloadable JSON file.",
    ),
    "pdf_generate": NodeKind(
        ReportConfig,
        OneValue,
        ObjectOutput,
        generate_pdf,
        label="PDF Report Generation",
        category="Files",
        testable=False,
        description="Generate a paginated PDF report from text or JSON.",
    ),
}
