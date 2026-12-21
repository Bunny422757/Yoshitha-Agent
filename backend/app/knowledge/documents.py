import csv
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import PurePosixPath

from defusedxml import ElementTree

from app.knowledge.text import clean

MAX_UPLOAD = 8 * 1024 * 1024
MAX_TEXT = 120_000
FORMATS = {"pdf", "docx", "txt", "csv", "xlsx"}


class DocumentError(ValueError):
    pass


def safe_name(filename: str) -> tuple[str, str]:
    filename = clean(filename)
    if not filename or len(filename) > 180 or any(char in filename for char in "/\\:\n\r") or filename in {".", ".."}:
        raise DocumentError("Use a plain supported document filename")
    extension = filename.rsplit(".", 1)[-1].casefold() if "." in filename else ""
    if extension not in FORMATS:
        raise DocumentError("Use PDF, DOCX, TXT, CSV or XLSX")
    return filename, extension


def office_text(raw: bytes, kind: str) -> str:
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        if (len(entries) > 512 or len(names) != len(entries) or sum(entry.file_size for entry in entries) > 24 * 1024 * 1024
                or any(entry.file_size > 8 * 1024 * 1024 or entry.flag_bits & 1 or "\\" in entry.filename
                       or PurePosixPath(entry.filename).is_absolute() or ".." in PurePosixPath(entry.filename).parts
                       or any(term in entry.filename.casefold() for term in ("vbaproject", "activex", "embeddings/"))
                       for entry in entries)):
            raise DocumentError("Unsafe or oversized Office archive")

        def read(name):
            return ElementTree.fromstring(archive.read(name))

        if "[Content_Types].xml" not in names:
            raise DocumentError("Invalid Office archive")
        manifest = read("[Content_Types].xml")
        if any("macroenabled" in item.get("ContentType", "").casefold() for item in manifest):
            raise DocumentError("Macro-enabled documents are rejected")
        if kind == "docx" and "word/document.xml" in names:
            paragraphs = []
            for para in read("word/document.xml").iterfind(".//{*}p"):
                value = "".join(element.text or "" for element in para.iterfind(".//{*}t"))
                style = para.find("{*}pPr/{*}pStyle")
                if style is not None and any(str(option).casefold().startswith(("heading", "title")) for option in style.attrib.values()):
                    value = "# " + value
                paragraphs.append(value)
            return "\n".join(paragraphs)
        if kind == "xlsx" and "xl/workbook.xml" in names:
            shared = []
            if "xl/sharedStrings.xml" in names:
                shared = ["".join(n.text or "" for n in item.iterfind(".//{*}t")) for item in read("xl/sharedStrings.xml")]
            output = []
            sheets = [name for name in sorted(names) if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")]
            for idx, sheet in enumerate(sheets[:30], 1):
                output.append(f"# Sheet {idx}")
                for row in read(sheet).iterfind(".//{*}row"):
                    values = []
                    for cell in row.findall("{*}c"):
                        if cell.find("{*}f") is not None:
                            continue
                        node = cell.find("{*}v")
                        value = (node.text or "") if node is not None else "".join(n.text or "" for n in cell.iterfind(".//{*}t"))
                        if cell.get("t") == "s" and value.isascii() and value.isdigit() and len(value) < 8:
                            idx_value = int(value)
                            value = shared[idx_value] if idx_value < len(shared) else ""
                        if value:
                            values.append(value)
                    output.append(" | ".join(values))
            return "\n".join(output)
    raise DocumentError("Office contents do not match the file extension")


def extract(raw: bytes, kind: str) -> tuple[str, str]:
    if not 0 < len(raw) <= MAX_UPLOAD or kind not in FORMATS:
        raise DocumentError("Unsupported, empty or oversized upload")
    try:
        if kind == "pdf":
            from pypdf import PdfReader

            if not raw.startswith(b"%PDF-"):
                raise DocumentError("Invalid PDF signature")
            pdf = PdfReader(io.BytesIO(raw), strict=True)
            if pdf.is_encrypted or len(pdf.pages) > 100:
                raise DocumentError("Encrypted PDFs and PDFs over 100 pages are unsupported")
            pages = []
            total = 0
            gaps = 0
            for idx, page in enumerate(pdf.pages, 1):
                text = page.extract_text() or ""
                gaps += len(text.strip()) < 12
                total += len(text)
                if total > MAX_TEXT:
                    raise DocumentError("Extracted text exceeds the processing limit")
                if text.strip():
                    pages.append(f"# Page {idx}\n{text}")
            if not pages or gaps > len(pdf.pages) // 2:
                return clean("\n".join(pages)), "needs_ocr"
            result = "\n".join(pages)
        elif kind in {"docx", "xlsx"}:
            if not raw.startswith(b"PK\x03\x04"):
                raise DocumentError("Invalid Office archive signature")
            result = office_text(raw, kind)
        else:
            result = raw.decode("utf-8-sig")
            if "\x00" in result:
                raise DocumentError("Text must be valid UTF-8 without binary data")
            if kind == "csv":
                result = "\n".join(" | ".join(row) for row in csv.reader(io.StringIO(result), strict=True))
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("The document could not be safely parsed") from None
    result = clean(result)
    if not result or len(result) > MAX_TEXT:
        raise DocumentError("Extracted text is empty or exceeds the processing limit")
    return result, "ready"


def extract_isolated(raw: bytes, kind: str) -> tuple[str, str]:
    try:
        environment = {key: value for key, value in os.environ.items()
                       if key in {"SYSTEMROOT", "WINDIR", "PATH", "LANG", "LC_ALL", "TMP", "TEMP"}}
        output = subprocess.run([sys.executable, "-m", "app.knowledge.documents", kind], input=raw, env=environment,
                                capture_output=True, timeout=14, check=False)
        if output.returncode or len(output.stdout) > MAX_TEXT * 8:
            raise DocumentError("The document parser stopped before completion")
        data = json.loads(output.stdout)
        if "error" in data:
            raise DocumentError(data["error"])
        return data["content"], data["processing"]
    except subprocess.TimeoutExpired:
        raise DocumentError("The document parser exceeded its time limit") from None


if __name__ == "__main__":
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_CPU, (10, 12))
    try:
        content, processing = extract(sys.stdin.buffer.read(MAX_UPLOAD + 1), sys.argv[1])
        print(json.dumps({"content": content, "processing": processing}))
    except DocumentError as error:
        print(json.dumps({"error": str(error)}))
