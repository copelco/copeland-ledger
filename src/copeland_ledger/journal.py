import datetime as dt
import re
from pathlib import Path

from beancount.core import data
from beancount.parser import printer

_DIRECTIVE_KEYWORDS = frozenset(
    {
        "option",
        "include",
        "plugin",
        "payee",
        "narration",
        "commodity",
        "open",
        "close",
        "balance",
        "price",
        "cost",
        "lot",
        "pad",
        "query",
        "note",
        "document",
        "invoice",
        "taxlot",
    }
)


def _is_directive(line: str) -> bool:
    if line[0] in (" ", "\t", ";", "#"):
        return False
    return line.split()[0] in _DIRECTIVE_KEYWORDS


def resolve_open_insertion(
    text: str, section_name: str, start: dt.date, after_line: int | None
) -> int:
    """Find the 1-based line after which open-period entries should be spliced.

    Matches a section header line starting with
    ``*** {section_name} {start:%Y-%m}`` — an exact header, an existing full
    dated header of the same month, or a shorter stub — and returns the last
    non-blank line of that section block, where the block ends at the next
    directive line, the next ``**``/``***`` header, or end of file.

    If no header matches, this is the create case: returns the line after the
    account's last balance assertion (``after_line``), or the file's last
    line when the account has no assertions.
    """
    lines = text.splitlines()
    prefix = f"*** {section_name} {start:%Y-%m}"
    header = None
    for i, line in enumerate(lines):
        if line.startswith(prefix):
            header = i
            break
    if header is None:
        if after_line is None:
            return len(lines)
        return after_line + 1
    end = len(lines)
    for j in range(header + 1, len(lines)):
        line = lines[j]
        if not line.strip():
            continue
        if line.startswith("*") or _is_directive(line):
            end = j
            break
    last = header
    for j in range(header, end):
        if lines[j].strip():
            last = j
    return last + 1


def format_entries(entries: list[data.Transaction]) -> str:
    """Serialize entries sorted by date, joined by one blank line, with all metadata stripped."""
    formatted = []
    for entry in sorted(entries, key=lambda e: e.date):
        clean = entry._replace(meta={}, postings=[p._replace(meta={}) for p in entry.postings])
        formatted.append(printer.format_entry(clean).rstrip("\n"))
    return "\n\n".join(formatted)


def insert_entries(text: str, after_line: int, entries: list[data.Transaction]) -> str:
    """Splice the entries, sorted by date and joined by blank lines, after the 1-based line after_line.

    Entry and posting metadata are stripped before formatting so no comment
    lines leak into the ledger.
    """
    block = format_entries(entries)
    lines = text.splitlines()
    lines[after_line:after_line] = block.splitlines()
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def resolve_closed_insertion(text: str, closing_lineno: int) -> int:
    """Line after which closed-period entries are spliced: immediately before the closing balance assertion."""
    return closing_lineno - 1


def resolve_year_file(source: Path, year: int) -> Path:
    """Return the sibling yearly file for ``year``.

    Replaces the first four-digit year in the filename; returns the path
    unchanged when the name holds no four-digit year.
    """
    name = re.sub(r"\d{4}", str(year), source.name, count=1)
    return source.with_name(name) if name != source.name else source


def ensure_include(root_text: str, rel_path: str) -> str:
    """Add ``include "<rel_path>"`` to the root journal, after the last include (or last option) line.

    No-op when the exact include line already exists.
    """
    line = f'include "{rel_path}"'
    lines = root_text.splitlines()
    if line in lines:
        return root_text
    last_include = last_option = -1
    for i, candidate in enumerate(lines):
        stripped = candidate.strip()
        if stripped.startswith("include "):
            last_include = i
        elif stripped.startswith("option "):
            last_option = i
    at = last_include if last_include != -1 else last_option
    lines.insert(at + 1, line)
    return "\n".join(lines) + ("\n" if root_text.endswith("\n") else "")
