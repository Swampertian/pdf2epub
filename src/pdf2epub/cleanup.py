"""
Deterministic repairs of marker's Markdown before it becomes XHTML.

join_split_paragraphs() undoes PDF page breaks: marker ends a paragraph at the
bottom of each page, so a sentence that continues on the next page becomes two
paragraphs ("...E poderia ter" / "permanecido assim..."). Measured on two full
books, about 95% of such pairs end exactly at a PDF page end.
"""
import re

_BLANK_LINES = re.compile(r"(\n(?:[ \t]*\n)+)")
# Blocks that are not running text: headings, lists, quotes, tables, images,
# HTML, footnote definitions, math and indented code.
_NOT_PROSE = re.compile(r"(?:#|[-*+] |\d+[.)] |>|\||!\[|<|\[\^|\$\$| {4}|\t)")
_FENCE = re.compile(r"^(?:```|~~~)", re.MULTILINE)
_TERMINAL = set(".!?…:;\"'”’»)]}")
_EMPHASIS = "*_"


def _is_prose(block: str) -> bool:
    return bool(block.strip()) and not _NOT_PROSE.match(block)


def _ends_sentence(block: str) -> bool:
    text = block.rstrip().rstrip(_EMPHASIS)
    return not text or text[-1] in _TERMINAL


def _starts_lowercase(block: str) -> bool:
    text = block.lstrip().lstrip(_EMPHASIS)
    return bool(text) and text[0].islower()


def _is_all_caps(block: str) -> bool:
    letters = [c for c in block if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def continues(previous: str, block: str) -> bool:
    """True when `block` is the rest of the sentence that `previous` leaves open."""
    return (
        _is_prose(previous) and _is_prose(block)
        and not _ends_sentence(previous)
        and not _is_all_caps(previous)       # titles, credits ("TRADUÇÃO DE ...")
        and _starts_lowercase(block)
    )


def _join(previous: str, block: str) -> str:
    previous, block = previous.rstrip(), block.strip()
    # A word hyphenated across the break keeps its hyphen ("bem-" + "vindo"):
    # without a dictionary we cannot tell a real compound from a broken word.
    separator = "" if previous.endswith("-") else " "
    return previous + separator + block


def join_split_paragraphs(markdown_text: str) -> str:
    """Merge paragraphs that a page break split in the middle of a sentence."""
    parts = _BLANK_LINES.split(markdown_text)   # block, separator, block, ...
    out: list[str] = [parts[0]]
    previous_mergeable = not _FENCE.search(parts[0])
    in_fence = len(_FENCE.findall(parts[0])) % 2 == 1
    for separator, block in zip(parts[1::2], parts[2::2]):
        mergeable = not in_fence and not _FENCE.search(block)
        if mergeable and previous_mergeable and continues(out[-1], block):
            out[-1] = _join(out[-1], block)
            continue
        out += [separator, block]
        previous_mergeable = mergeable
        if len(_FENCE.findall(block)) % 2:
            in_fence = not in_fence
    return "".join(out)
