from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import PureWindowsPath
import re

from pypdf import PdfReader
from pypdf.errors import DependencyError, PyPdfError, WrongPasswordError

from .store import normalize


MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 300
MAX_PAGE_STREAM_BYTES = 4 * 1024 * 1024
MAX_EXTRACTED_CHARS = 2_000_000
SECTION_CHARS = 4_000
MAX_SECTIONS = 5_000
MEDIA_TYPES = {".pdf": "application/pdf", ".txt": "text/plain", ".md": "text/markdown", ".json": "application/json"}
LEGAL_HEADING = re.compile(r"^\s*(?:cl[áa]usula|art(?:igo|\.)|se[çc][ãa]o|cap[íi]tulo)\s+[\wºª.-]+", re.I)
MARKDOWN_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
MARKDOWN_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
TYPE_PREFIXES = (
    ("Contrato", r"(?:minuta de )?(?:contrato|termo aditivo|aditivo contratual)\b"),
    ("Política", r"(?:minuta de )?politica\b"),
    ("Norma", r"(?:lei(?: complementar)?|decreto(?:-lei)?|resolucao|portaria)\s+(?:n[ºo.]?\s*)?\d"),
    ("E-mail", r"(?:e-?mail\b|de:\s*\S)"),
    ("Solicitação", r"(?:solicitacao|pedido)\s+de\b"),
)


class IngestionError(ValueError):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class ParsedUpload:
    filename: str
    extension: str
    media_type: str
    content: str
    sections: dict[str, str]
    section_pages: dict[str, int]
    page_count: int | None
    sha256: str
    warnings: list[str]
    suggested_type: str | None


def _chunks(text: str):
    text = text.strip()
    offset = 0
    while len(text) - offset > SECTION_CHARS:
        limit = offset + SECTION_CHARS
        minimum = offset + SECTION_CHARS // 2
        for separator in ("\n\n", "\n", " "):
            boundary = text.rfind(separator, minimum, limit)
            if boundary >= 0:
                limit = boundary + len(separator)
                break
        if chunk := text[offset:limit].strip():
            yield chunk
        offset = limit
    if tail := text[offset:].strip():
        yield tail


def _text_blocks(content: str, markdown: bool):
    title = "Texto original"
    heading, fence = None, None
    lines = []
    for line in content.splitlines():
        delimiter = MARKDOWN_FENCE.match(line) if markdown else None
        if delimiter:
            marker, rest = delimiter.groups()
            if not fence:
                fence = marker
            elif marker.startswith(fence) and not rest.strip():
                fence = None
            lines.append(line)
            continue
        match = (MARKDOWN_HEADING if markdown else LEGAL_HEADING).match(line) if not fence else None
        if match:
            body = "\n".join(lines).strip()
            if body or heading:
                yield title, body or heading
            heading = line.strip()
            title = (match[1] if markdown else match[0]).strip()
            lines = [] if markdown else [line]
        else:
            lines.append(line)
    body = "\n".join(lines).strip()
    if body or heading:
        yield title, body or heading


def _invalid_constant(token: str):
    raise ValueError(token)


def _json_blocks(content: str):
    try:
        value = json.loads(content, parse_constant=_invalid_constant)
        if isinstance(value, dict) and value:
            items = value.items()
        elif isinstance(value, list) and value:
            items = ((f"Item {i}", item) for i, item in enumerate(value, 1))
        else:
            items = [("Texto original", value)]
        for title, value in items:
            body = json.dumps(value, ensure_ascii=False, indent=2)
            yield _valid_unicode(title) or "Campo sem nome", _valid_unicode(body)
    except (ValueError, RecursionError) as exc:
        raise IngestionError(422, "Conteúdo inválido. Envie um JSON válido em UTF-8.") from exc


def _valid_unicode(text: str):
    return text.encode("utf-8", errors="backslashreplace").decode("utf-8")


def _numbered_sections(blocks):
    sections = {}
    for title, text in blocks:
        for chunk in _chunks(text):
            if len(sections) == MAX_SECTIONS:
                raise IngestionError(413, f"O documento ultrapassa o limite de {MAX_SECTIONS} seções.")
            sections[f"{len(sections) + 1} · {title[:120]}"] = chunk
    return sections


def _pdf_sections(payload: bytes):
    if not payload.startswith(b"%PDF-"):
        raise IngestionError(422, "O arquivo não contém um PDF válido.")
    sections, section_pages = {}, {}
    characters, empty_pages = 0, 0
    try:
        reader = PdfReader(BytesIO(payload))
        if reader.is_encrypted:
            raise IngestionError(422, "O PDF está protegido. Envie uma cópia sem senha.")
        page_count = len(reader.pages)
        if not page_count:
            raise IngestionError(422, "O PDF não contém páginas.")
        if page_count > MAX_PDF_PAGES:
            raise IngestionError(413, f"O limite é de {MAX_PDF_PAGES} páginas por PDF.")
        for number, page in enumerate(reader.pages, 1):
            stream = page.get_contents()
            if stream is not None and len(stream.get_data()) > MAX_PAGE_STREAM_BYTES:
                raise IngestionError(413, f"A página {number} excede o limite de complexidade do PDF.")
            extracted = _valid_unicode(page.extract_text()).replace("\x00", "").strip()
            if not extracted:
                empty_pages += 1
                continue
            characters += len(extracted)
            if characters > MAX_EXTRACTED_CHARS:
                raise IngestionError(413, "O PDF ultrapassa o limite de texto extraído.")
            for part, chunk in enumerate(_chunks(extracted), 1):
                section = f"Página {number}" if part == 1 else f"Página {number} · trecho {part}"
                sections[section] = chunk
                section_pages[section] = number
    except IngestionError:
        raise
    except (WrongPasswordError, DependencyError) as exc:
        raise IngestionError(422, "O PDF está protegido. Envie uma cópia sem senha.") from exc
    except (PyPdfError, ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError) as exc:
        raise IngestionError(422, "Não foi possível ler o PDF. Verifique se o arquivo está íntegro.") from exc
    warnings = []
    if empty_pages == page_count:
        warnings.append("Nenhuma página contém texto extraível. O PDF original foi preservado. Use OCR para pesquisar o conteúdo.")
    elif empty_pages:
        warnings.append(f"Páginas sem texto extraível: {empty_pages} de {page_count}. O PDF original foi preservado.")
    return sections, section_pages, page_count, warnings


def _suggest_type(filename: str, content: str):
    initial_lines = content[:1200].splitlines()[:4]
    candidates = [PureWindowsPath(filename).stem, *initial_lines]
    for candidate in candidates:
        heading = normalize(candidate).replace("_", " ").lstrip("# \t")
        for label, pattern in TYPE_PREFIXES:
            if re.match(pattern, heading):
                return label
    return None


def parse_upload(filename: str | None, payload: bytes) -> ParsedUpload:
    name = PureWindowsPath(filename or "").name
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    extension = PureWindowsPath(name).suffix.lower()
    if extension not in MEDIA_TYPES:
        raise IngestionError(415, "Envie PDF, TXT, Markdown ou JSON.")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise IngestionError(413, "O limite é 10 MiB por arquivo.")
    section_pages, page_count, warnings = {}, None, []
    if extension == ".pdf":
        sections, section_pages, page_count, warnings = _pdf_sections(payload)
        content = "\n\n".join(sections.values())
    else:
        try:
            content = payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise IngestionError(422, "Conteúdo inválido. Use um arquivo em UTF-8.") from exc
        if not content.strip():
            raise IngestionError(422, "O documento está vazio.")
        if "\x00" in content:
            raise IngestionError(422, "Conteúdo inválido. Use um arquivo de texto em UTF-8.")
        blocks = _json_blocks(content) if extension == ".json" else _text_blocks(content, extension == ".md")
        sections = _numbered_sections(blocks)
    if len(name) > 255:
        name = name[:255 - len(extension)] + extension
    return ParsedUpload(name, extension, MEDIA_TYPES[extension], content, sections, section_pages, page_count,
                        sha256(payload).hexdigest(), warnings, _suggest_type(name, content))
