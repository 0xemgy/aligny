#!/usr/bin/env python3
"""Align C initializer tables inside ``// clang-format off`` / ``// clang-format on`` regions.

This is a focused table formatter, not a C parser. A region is formatted only if
it holds exactly one table of this form (anything else is left unchanged):

    // clang-format off
    // label, label, ...          header: one label per column (or per list item)
    { value, value, ... },        positional rows, or
    [KEY] = { value, value, ... },  designated rows; every row ends with ","
                                  (optionally followed by a "// ..." comment);
                                  blank lines may separate rows
    // clang-format on

Rows are indented like the "off" marker, and the first value sits on the next tab
stop. Commas and closing braces sit on the first tab stop (4 characters by default,
counted from the start of the line) after the widest cell of their column, header
labels included, so at least one space precedes them; every comma is followed by
exactly one space. A column may hold nested designated initializers, written
``{ .member = value }`` in every row; their "=" and "}" are aligned as well. It
may also hold nested lists ``{ a, b }`` with the same number of items in every
row; their items are aligned. The header may label each item instead; then braced
cells are laid out like rows, with their items on tab stops. A designator
shared by every row of a column (``.config = value``) leads its cells.

One column may pick a union member per row (``.cfg.digital = { a, b }``). Then
there is a header line per type (``.cfg.digital pin, ...``, or ``.cfg pin, ...``
for every type without one), also between rows and repeated; items are aligned
per type, and the closing "}" lines up for every type.

A region without a table is aligned too if all its lines of code, at least two, follow
one schema: assignments (also ``[KEY] = 1,``), ``#define``s with a value, calls of one
function, or one-line ``if (...) { ... }``. Their "=", values, commas, braces and
trailing comments go on tab stops (``--tables-only`` turns this off).

Between ``// aligny off`` and ``// aligny on`` nothing changes.

With ``--clang-format EXE`` the input is passed through clang-format first, so one
command can serve as the editor's formatter. clang-format is told the file's name
(``--assume-filename``), so its style is found and applied as for that file.
"""

from __future__ import annotations

# glob, shutil and subprocess are imported where they are needed: an editor runs
# aligny on every save, and most runs need none of them.
import argparse
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

__version__ = "0.2.0"

DEFAULT_TAB_WIDTH = 4
ENCODING = "utf-8"

EXIT_OK = 0
EXIT_UNALIGNED = 1  # --dry-run found unaligned tables or tables left unchanged
EXIT_ERROR = 2  # usage, file or clang-format errors
GLOB_CHARS = frozenset("*?[")

OFF_RE = re.compile(r"^([ \t]*)//\s*clang-format\s+off\b")
ON_RE = re.compile(r"^[ \t]*//\s*clang-format\s+on\b")
# aligny's own markers (D41), written as clang-format accepts its own: "// aligny off",
# "/* aligny off */" or "// aligny off: reason".
SWITCH_RE = re.compile(r"^[ \t]*(?://|/\*)\s*aligny\s+(off|on)\s*(?::.*|\*/\s*)?$")
LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+\Z")
HEADER_RE = re.compile(r"^\s*//(.*)$")
NESTED_DESIGNATOR_RE = re.compile(r"^(?:\.\s*[A-Za-z_]\w*|\[[^\]]*\])\s*=(?!=)")
# A list item's designator, possibly chained: ".get.digital = x", "[0].a = x".
ITEM_DESIGNATOR_RE = re.compile(r"^((?:\.\s*[A-Za-z_]\w*|\[[^\]]*\])+)\s*=(?!=)\s*")
# A union member picked per row: ".cfg.digital = { ... }".
TYPED_DESIGNATOR_RE = re.compile(r"^(\.\s*[A-Za-z_]\w*)\s*(\.\s*[A-Za-z_]\w*)\s*=(?!=)\s*")
# A union member's item that is a nested struct: ".value_1 = { ... }".
STRUCT_ITEM_RE = re.compile(r"^(\.\s*[A-Za-z_]\w*)\s*=(?!=)\s*")
MEMBER_RE = re.compile(r"^\.[A-Za-z_]\w*$")

OPENERS = {"(": ")", "[": "]", "{": "}"}
CLOSERS = frozenset(OPENERS.values())
LINE_COMMENT = "//"
# What the scanner needs from a line: literals and block comments are matched whole
# (and skipped); brackets, commas and "//" are tokens, and so are a quote or "/*" that
# do not match as a whole (unterminated). Everything else is skipped by the search.
TOKEN_RE = re.compile(
    r"""
      "(?:[^"\\]|\\.)*"
    | '(?:[^'\\]|\\.)*'
    | /\*.*?\*/
    | (?P<token>//|/\*|["'(){}\[\],])
    """,
    re.VERBOSE | re.DOTALL,
)

# What the like-line schemas need: as TOKEN_RE, and the operators and ends of statements.
CODE_TOKEN_RE = re.compile(
    r"""
      "(?:[^"\\]|\\.)*"
    | '(?:[^'\\]|\\.)*'
    | /\*.*?\*/
    | (?P<token>//|/\*|::|["'(){}\[\],;:?]|<<=|>>=|[=!<>]=|[-+*/%&|^]?=)
    """,
    re.VERBOSE | re.DOTALL,
)
UNTERMINATED = ("/*", '"', "'")
LINE_ENDS = (";", ",")
ASSIGNMENTS = frozenset(["=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="])
DEFINE_RE = re.compile(r"^(#[ \t]*define)\s+([A-Za-z_]\w*(?:\([^()]*\))?)\s+(\S.*)$")
IF_RE = re.compile(r"^if\s*\(")
CALL_RE = re.compile(r"^((?:\(\s*void\s*\)\s*)?[A-Za-z_]\w*(?:\s*(?:\.|->|::)\s*[A-Za-z_]\w*)*)\s*\(")
KEYWORD_RE = re.compile(r"^(?:if|else|for|while|do|switch|case|default|return|goto|sizeof)\b")
# A member's type once the insides of its brackets are taken out: words (qualifiers, macros,
# "struct x"), "()" after a word (attributes, "_Alignas(8)", "typeof(x)"), "[]" (C23
# attributes) and "*"s.
MEMBER_TYPE_RE = re.compile(r"^(?:\[\]\s*)*[A-Za-z_]\w*(?:\s*(?:[A-Za-z_]\w*|\(\)|\*))*$")
NAME_END_RE = re.compile(r"(?<!\w)[A-Za-z_]\w*$")
HANGING_STARS_RE = re.compile(r"\*(?:\s*\*)*$")
MEMBER_COMMENT_RE = re.compile(r"^/\*\*<.*\*/$")  # D56: the only comment a member may have

HEADER_LEAD = "// "  # the header's first label needs room after "//"
DESIGNATED_LEAD = "= { "  # exactly one space between "=" and "{"
ROW_END = "},"
MAX_PROBLEMS = 5  # problems shown per table with --verbose; the rest are counted
EXCERPT_WIDTH = 100  # longer lines are cut around the column in --verbose excerpts


@dataclass
class Member:
    """A nested designated cell such as ``{ .analog = 21.5f }``."""

    designator: str  # ".analog" or "[0]"
    value: str


@dataclass
class NestedList:
    """A nested positional list such as ``{ 3, 4 }``."""

    items: list[str]


Value = str | Member | NestedList


@dataclass
class DesignatedCell:
    """A cell with a designator, such as ``.config = { 1, 2 }``."""

    designator: str  # ".config" or "[0]"
    value: Value


# An item of a union member: plain text, or a nested struct ``.value_1 = { a, b }``
# (a DesignatedCell whose value is a NestedList).
UnionItem = str | DesignatedCell


@dataclass
class TypedCell:
    """A union member chosen per row, such as ``.cfg.digital = { 3, false, 20 }``."""

    prefix: str  # ".cfg", the same in every row
    member: str  # ".digital", the type; it may differ from row to row
    items: list[UnionItem]

    @property
    def designator(self) -> str:
        return self.prefix + self.member

    @property
    def shape(self) -> tuple[tuple[str | int, ...], ...]:
        return tuple(cell_shape(item) for item in self.items)

    @property
    def label_count(self) -> int:
        """One label per item, and per item of a nested struct."""
        return sum(item_count(item) for item in self.items)


Cell = Value | DesignatedCell | TypedCell


def cell_shape(cell: Cell) -> tuple[str | int, ...]:
    """Cells of one column must share a shape: plain, member, or a list of equal length,
    and the same designator, if any."""
    if isinstance(cell, DesignatedCell):
        return (cell.designator, *cell_shape(cell.value))
    if isinstance(cell, Member):
        return ("member", 1)
    if isinstance(cell, NestedList):
        return ("list", len(cell.items))
    return ("plain", 0)


def item_count(cell: Cell) -> int:
    """How many header labels a column takes when it is labelled per item."""
    if isinstance(cell, DesignatedCell):
        return item_count(cell.value)
    return len(cell.items) if isinstance(cell, NestedList) else 1


@dataclass
class Row:
    """One single-line initializer row, e.g. ``[KEY] = { 1, 2 },``."""

    designator: str | None  # "[KEY]" for designated rows, None for positional rows
    values: list[Cell]
    comment: str = ""  # trailing "// ..." comment, or ""
    line: int = 0  # 1-based line in the file, for messages
    text: str = ""  # the line without its line ending, to locate problems in it
    fixes: list[Problem] = field(default_factory=list)  # what the layout corrects (D34)


@dataclass
class Problem:
    """Something that keeps a region from being a conformant table, for messages; or,
    as a fix, something the layout corrects (D34), noted in dry runs (D35)."""

    reason: str
    line: int = 0  # 1-based line in the file
    column: int | None = None  # 0-based index in that line; None for the whole line
    span: int = 1  # characters marked from the column on
    hint: str = ""  # how to fix it, where that is mechanical
    text: str = ""  # the line, tabs expanded; filled in for messages


class NotConformant(Exception):
    """Why a region is left unchanged: one problem, or one per row that has one."""

    def __init__(
        self, reason: str = "", line: int = 0, column: int | None = None, span: int = 1, hint: str = ""
    ) -> None:
        super().__init__(reason)
        self.problems = [Problem(reason, line, column, span, hint)]

    @classmethod
    def of(cls, problems: list[Problem]) -> NotConformant:
        exc = cls(problems[0].reason)
        exc.problems = problems
        return exc

    @property
    def reason(self) -> str:
        return self.problems[0].reason


class NoUnionColumn(NotConformant):
    """The union reading found no union column. The reason is "", or what is wrong with a
    column that a header labels as a union column; then it wins over the plain reading's."""


@dataclass
class Skipped:
    """A region left unchanged, and why: its problems, or none if it holds no table."""

    line: int  # 1-based line of the first problem, or of the "off" marker
    reason: str  # the first problem's reason, or that the region holds no table
    problems: list[Problem] = field(default_factory=list)
    like_lines: bool = False  # a group of like lines (members, D56), not a table


@dataclass
class TableInfo:
    """Where a conformant table, or a group of like lines, starts and whether aligning it
    changed anything."""

    line: int  # 1-based line of the header comment, or of the first like line
    column: int  # 1-based column of the header's "//", tabs counted to the next stop
    changed: bool
    fixes: list[Problem] = field(default_factory=list)  # corrected on the way (D34)
    like_lines: bool = False  # a group of like lines, not a table


@dataclass
class UnionColumn:
    """The column of a table whose rows pick a union member (``.cfg.digital = { ... }``).

    Every header line labels the items of one type (``.cfg.digital pin, ...``) or of
    every type without a header of its own (``.cfg pin, ...``). Types whose labels are
    the same form one group, and the items of a group are aligned together.
    """

    column: int
    groups: list[list[str]]  # item labels per group
    row_groups: list[int]  # the group of each row
    headers: list[tuple[str, int]]  # per header line: the word above the designator, its group


@dataclass
class Table:
    labels: list[list[str]]  # per value column: one label, or one per nested-list item
    rows: list[Row]
    per_item: bool = False  # the header labels every nested-list item
    union: UnionColumn | None = None  # only tables with a union column have several headers
    fixes: list[Problem] = field(default_factory=list)  # what the layout corrects (D34)

    @property
    def header_count(self) -> int:
        return len(self.union.headers) if self.union else 1

    @property
    def designated(self) -> bool:
        return self.rows[0].designator is not None


# --------------------------------------------------------------------------- scanning


def split_braced(text: str) -> tuple[int, list[str]] | None:
    """Find the bracket that closes the opener at ``text[0]``, and split what it encloses
    on its top-level commas, in one pass; the scan stops at that bracket.

    Literals and block comments are skipped. Returns the closing bracket's index and
    the stripped parts, or None if the brackets do not match, a literal or block
    comment is unterminated, or a line comment comes first.
    """
    if not text or text[0] not in OPENERS:
        return None
    stack: list[str] = []  # the closers still expected; text[0] is the first token
    parts: list[str] = []
    start = 1
    for match in TOKEN_RE.finditer(text):
        token = match["token"]
        if token is None:  # a whole literal or block comment
            continue
        if token in OPENERS:
            stack.append(OPENERS[token])
        elif token in CLOSERS:
            if stack.pop() != token:
                return None
            if not stack:
                parts.append(text[start : match.start()])
                return match.start(), [part.strip() for part in parts]
        elif token == ",":
            if len(stack) == 1:
                parts.append(text[start : match.start()])
                start = match.end()
        else:  # "//", or an unterminated literal or block comment
            return None
    return None


def find_closing(text: str) -> int | None:
    """Return the index of the bracket that closes the opener at ``text[0]``."""
    split = split_braced(text)
    return None if split is None else split[0]


def braced_items(value: str) -> list[str] | None:
    """The items of a value that is one pair of braces, ``{ a, b }``; None for others."""
    split = split_braced(value) if value.startswith("{") else None
    return split[1] if split is not None and split[0] == len(value) - 1 else None


# --------------------------------------------------------------------------- locating
# Only for messages: these run when a region is left unchanged, never on the way to an
# aligned table.


def column_of(content: str, suffix: str) -> int:
    """Where ``suffix``, an end of ``content.strip()``, starts in ``content``."""
    return len(content.rstrip()) - len(suffix)


def part_starts(text: str, parts: list[str]) -> list[int]:
    """Where each part of ``split_braced(text)`` starts in ``text``; an empty part at the
    comma or bracket after it. The parts are stripped, so only whitespace lies between
    a comma and the next part."""
    starts = []
    index = 1
    for part in parts:
        index = text.find(part, index) if part else len(text) - len(text[index:].lstrip())
        starts.append(index)
        index = text.find(",", index + len(part)) + 1
    return starts


def row_layout(content: str) -> tuple[list[tuple[int, int]], int]:
    """Where the values of a parsed row start and how long they are, and where its "}"
    is, as indices in ``content``."""
    rest = content.strip()
    if rest.startswith("["):
        rest = rest[(find_closing(rest) or 0) + 1 :].lstrip()[1:].lstrip()
    brace = column_of(content, rest)
    end, values = split_braced(rest) or (0, [])
    starts = part_starts(rest, values)
    return [(brace + start, len(value)) for start, value in zip(starts, values, strict=True)], brace + end


def value_span(row: Row, k: int) -> tuple[int, int]:
    """Where value ``k`` of a row starts in its line, and how long it is."""
    return row_layout(row.text)[0][k]


def label_spans(content: str) -> list[tuple[int, int]]:
    """Where each label of a header comment starts in ``content``, and how long it is; an
    empty label at the comma (or line end) after it. ``content`` is a header line."""
    index = content.index("//") + len("//")
    spans = []
    for piece in content[index:].split(","):
        label = piece.strip()
        start = index + len(piece) - len(piece.lstrip()) if label else index + len(piece)
        spans.append((start, len(label)))
        index += len(piece) + 1
    return spans


def comment_column(content: str) -> int:
    """Where the "//" of a header comment is."""
    return content.find(LINE_COMMENT)


def shorten(text: str, width: int = 60) -> str:
    return text if len(text) <= width else text[: width - 3] + "..."


def example_header(count: int) -> str:
    """``// a, b, c`` with ``count`` labels."""
    names = [chr(ord("a") + k) if count <= 26 else f"c{k + 1}" for k in range(count)]
    return "// " + ", ".join(names)


# --------------------------------------------------------------------------- parsing


def split_eol(line: str) -> tuple[str, str]:
    content = line.rstrip("\r\n")
    return content, line[len(content) :]


def parse_row(content: str) -> Row | Problem:
    """Parse ``{ ... },`` or ``[KEY] = { ... },`` on a single line, or say why it is not a
    row (the problem's column is an index in ``content``)."""
    text = content.strip()
    designator = None
    rest = text
    if text.startswith("["):
        end = find_closing(text)
        if end is None:
            return Problem('the "[" of the key is not closed', column=column_of(content, text))
        designator = text[: end + 1]
        rest = text[end + 1 :].lstrip()
        if not rest.startswith("="):
            return Problem('the key is not followed by "="', column=column_of(content, rest))
        rest = rest[1:].lstrip()
        if not rest.startswith("{"):
            return Problem('the key is not followed by "= {"', column=column_of(content, rest))
    if not rest.startswith("{"):
        return Problem(
            'neither a row "{ ... }," nor a header comment "// label, ..."',
            column=column_of(content, text),
            span=len(text),
        )
    split = split_braced(rest)
    if split is None:
        return Problem(
            'the row\'s "{" is not closed on this line (rows must be single lines)',
            column=column_of(content, rest),
            hint="join the row onto one line, or close what it leaves open (a bracket, string or comment)",
        )
    end, values = split
    fixes: list[Problem] = []
    brace = column_of(content, rest) + end
    comment = rest[end + 1 :].strip()
    if comment.startswith(","):
        comment = comment[1:].strip()
    elif not comment or comment.startswith(LINE_COMMENT) or as_line_comment(comment):
        fixes.append(Problem('formatting adds "," after "}"', column=brace))
    else:
        return Problem('the row does not end with "},"', column=brace)
    if comment and not comment.startswith(LINE_COMMENT):
        line_comment = as_line_comment(comment)
        column = column_of(content, comment)
        if line_comment is None:
            return Problem(
                'only a "// ..." comment may follow a row',
                column=column,
                span=len(comment),
                hint='write it as a "// ..." comment' if comment.startswith("/*") else "",
            )
        fixes.append(Problem(f'formatting writes the comment as "{shorten(line_comment)}"', column=column))
        comment = line_comment
    if len(values) > 1 and values[-1] == "" and "" not in values[:-1]:  # "{ 1, 2, }"
        comma = len(rest[:end].rstrip()) - 1
        fixes.append(
            Problem('formatting removes the "," before "}"', column=column_of(content, rest) + comma)
        )
        values = values[:-1]
    if "" in values:  # also rejects "{}" and "{ 1, , 2 }"
        k = values.index("")
        start = part_starts(rest, values)[k]
        if k:  # mark the "," before the empty value
            start = rest.rfind(",", 0, start)
        return Problem(
            'the row has an empty value ("{}" or a trailing comma)',
            column=column_of(content, rest) + start,
            hint='remove the extra ","' if len(values) > 1 else "",
        )
    return Row(designator, values, comment, text=content, fixes=fixes)


def as_line_comment(text: str) -> str | None:
    """``/* c */`` written as ``// c`` (D34); None for anything else, also for Doxygen's
    ``/** c */`` and ``/*! c */``, whose ``//`` form (``///``, ``//!``) is a choice."""
    if not text.startswith("/*") or not text.endswith("*/") or len(text) < 5:
        return None
    inner = text[2:-2]
    if inner[0] in "*!" or "*/" in inner:
        return None
    return f"{LINE_COMMENT} {inner.strip()}".rstrip()


def parse_header(content: str) -> list[str] | None:
    """Parse a ``// a, b, c`` header comment into its labels."""
    match = HEADER_RE.match(content)
    if match is None or OFF_RE.match(content) or ON_RE.match(content):
        return None
    labels = [label.strip() for label in match[1].split(",")]
    return None if "" in labels else labels


def uses_designator(value: str) -> bool:
    """True if a cell is (or wraps in braces) a designated initializer like ``.analog = 1``."""
    if NESTED_DESIGNATOR_RE.match(value):
        return True
    items = braced_items(value)
    return items is not None and any(uses_designator(item) for item in items if item)


def parse_cell(value: str) -> Cell | None:
    """Parse a cell: a value, optionally designated as in ``.config = value``."""
    match = NESTED_DESIGNATOR_RE.match(value)
    if match is None:
        return parse_value(value)
    inner = parse_value(value[match.end() :].strip())
    return None if inner is None else DesignatedCell(value[: match.end() - 1].strip(), inner)


def parse_value(value: str) -> Value | None:
    """Keep a plain value as text; parse ``{ .member = value }`` and ``{ a, b }``.

    Returns None for what is not supported: a missing value, a second designator
    (``.a = .b = 1``), several designators in one pair of braces, deeper nested
    designators, and empty or trailing-comma lists such as ``{}`` or ``{ 1, }``.
    """
    if not value or NESTED_DESIGNATOR_RE.match(value):
        return None
    parts = braced_items(value)
    if parts is None:
        return value
    if "" in parts:
        return None
    if not any(uses_designator(part) for part in parts):
        return NestedList(parts)
    match = NESTED_DESIGNATOR_RE.match(parts[0]) if len(parts) == 1 else None
    if match is None:
        return None
    member_value = parts[0][match.end() :].strip()
    if not member_value or uses_designator(member_value):
        return None
    return Member(parts[0][: match.end() - 1].strip(), member_value)


def cell_problem(value: str) -> str:
    """Why parse_cell rejects ``value``, for messages."""
    match = NESTED_DESIGNATOR_RE.match(value)
    inner = value[match.end() :].strip() if match else value
    if not inner:
        return "a designator without a value"
    if NESTED_DESIGNATOR_RE.match(inner):
        return "two designators in one cell"
    parts = braced_items(inner)
    if parts is not None and "" in parts:
        return 'an empty list item ("{}" or a trailing comma)'
    return "only one designated member per pair of braces, and no designators deeper inside"


def plural(number: int, word: str) -> str:
    """``1 label``, ``2 labels``."""
    return f"{number} {word}{'' if number == 1 else 's'}"


def describe_shape(shape: tuple[str | int, ...]) -> str:
    """Name a cell_shape for messages, e.g. ``a list of 2 items``."""
    *designator, kind, size = shape
    names = {"plain": "a plain value", "member": '"{ .member = value }"'}
    text = names.get(str(kind), f"a list of {plural(int(size), 'item')}")
    return f'"{designator[0]} = " and {text}' if designator else text


def parse_cells(rows: list[Row]) -> list[Row]:
    """Return the rows with their cells parsed; raise NotConformant if a column is not
    consistent.

    A column must hold the same kind of cell in every row: plain values,
    ``{ .member = value }`` or nested lists with the same number of items, each
    with the same designator (``.config = ...``) or none. Cells that are parsed
    already are kept.
    """
    parsed = []
    problems: list[Problem] = []
    for row in rows:
        cells = []
        for k, value in enumerate(row.values):
            cell = parse_cell(value) if isinstance(value, str) else value
            if cell is None:
                reason = f"value {k + 1} is not supported: {cell_problem(str(value))}"
                problems.append(row_problem(reason, row, k, len(problems)))
                break
            cells.append(cell)
        parsed.append(Row(row.designator, cells, row.comment, row.line, row.text))
    if problems:
        raise NotConformant.of(problems)
    first = [cell_shape(cell) for cell in parsed[0].values]
    for row in parsed:
        for k, cell in enumerate(row.values):
            shape = cell_shape(cell)
            if shape != first[k]:
                reason = (
                    f"column {k + 1} has {describe_shape(shape)} here, "
                    f"but {describe_shape(first[k])} in the first row (line {parsed[0].line})"
                )
                problems.append(row_problem(reason, row, k, len(problems)))
                break
    if problems:
        raise NotConformant.of(problems)
    return parsed


def row_problem(reason: str, row: Row, k: int | None, found: int, hint: str = "") -> Problem:
    """A problem with value ``k`` of a row (None: the whole row). Only the first
    MAX_PROBLEMS problems are shown, so the others (``found`` before it) are not located."""
    if found >= MAX_PROBLEMS:
        return Problem(reason, row.line)
    if k is None:
        return Problem(reason, row.line, column_of(row.text, row.text.strip()), hint=hint)
    start, length = value_span(row, k)
    return Problem(reason, row.line, start, max(length, 1), hint)


@dataclass
class Line:
    """A non-blank line of a region: a row, a header comment, or neither (None, None)."""

    row: Row | None
    header: list[str] | None
    number: int  # 1-based line in the file
    text: str  # the line without its line ending
    problem: Problem | None = None  # why it is neither
    fixes: list[Problem] = field(default_factory=list)  # what the layout corrects (D34)


def parse_line(line: str, number: int) -> Line:
    content = split_eol(line)[0]
    row = parse_row(content)
    if isinstance(row, Row):
        row.line = number
        for fix in row.fixes:
            fix.line = number
        return Line(row, None, number, content, fixes=row.fixes)
    header = parse_header(content)
    fixes = []
    if header is None and HEADER_RE.match(content):
        labels = [label.strip() for label in HEADER_RE.match(content)[1].split(",")]
        if len(labels) > 1 and labels[-1] == "" and "" not in labels[:-1]:  # "// a, b,"
            header = labels[:-1]
            column = content.rstrip().rfind(",")
            fixes.append(Problem('formatting removes the "," at the end of the header', number, column))
        else:
            start = next(start for (start, length) in label_spans(content) if not length)
            row = Problem(
                'a header comment with an empty label (",," or a "," at the end)',
                column=start,
                hint='remove the extra "," or add the missing label',
            )
    row.line = number
    return Line(None, header, number, content, row, fixes)


def parse_table(lines: list[str], numbers: list[int]) -> Table:
    """Parse the lines between the markers as one table; raise NotConformant if it is not.

    ``numbers`` are the lines' 1-based numbers in the file. A table has one header
    line, unless it has a union column (see parse_union_table).
    """
    if len(lines) < 2:
        raise NotConformant("a table needs a header line and at least one row", numbers[0])
    parsed = [parse_line(line, number) for line, number in zip(lines, numbers, strict=True)]
    problems = [line.problem for line in parsed if line.row is None and line.header is None]
    if problems:
        raise NotConformant.of([problem for problem in problems if problem is not None])
    try:
        table = parse_plain_table(parsed)
    except NotConformant as plain:
        try:
            table = parse_union_table(parsed)
        except NoUnionColumn as union:
            raise (union if union.reason else plain) from None
    table.fixes = [fix for line in parsed for fix in line.fixes]
    return table


def check_rows(rows: list[Row]) -> None:
    """All rows have the same number of values and are all designated or all positional."""
    first = rows[0]
    ncols = len(first.values)
    designated = first.designator is not None
    problems: list[Problem] = []
    for row in rows:
        if len(row.values) != ncols:
            count = plural(len(row.values), "value")
            reason = f"this row has {count}, the first row (line {first.line}) has {ncols}"
            problems.append(row_problem(reason, row, min(ncols, len(row.values) - 1), len(problems)))
            if len(row.values) < ncols and problems[-1].column is not None:  # mark the "}"
                problems[-1].column, problems[-1].span = row_layout(row.text)[1], 1
        elif (row.designator is not None) != designated:
            has = 'has no "[KEY] ="' if designated else 'has "[KEY] ="'
            reason = f"this row {has}, unlike the first row (line {first.line})"
            hint = 'give every row a "[KEY] =", or none'
            problems.append(row_problem(reason, row, None, len(problems), hint))
    if problems:
        raise NotConformant.of(problems)


def missing_header(line: Line) -> NotConformant:
    """The table starts with a row: suggest a header with one label per value."""
    count = len(line.row.values) if line.row is not None else 1
    return NotConformant(
        'the table does not start with a header comment "// label, ..."',
        line.number,
        column_of(line.text, line.text.strip()),
        hint=f'add a header comment with one label per value above this row, e.g. "{example_header(count)}"',
    )


def parse_plain_table(lines: list[Line]) -> Table:
    """Parse a header line followed by rows."""
    header = lines[0].header
    if header is None:
        raise missing_header(lines[0])
    second = next((line for line in lines[1:] if line.header is not None), None)
    if second is not None:
        raise NotConformant(
            'a second header line, but no column picks a union member (".cfg.type = { ... }") in every row',
            second.number,
            comment_column(second.text),
            hint="remove this header line",
        )
    raw = [line.row for line in lines[1:] if line.row is not None]
    check_rows(raw)
    designated = raw[0].designator is not None
    rows = parse_cells(raw)
    counts = [item_count(cell) for cell in rows[0].values]
    labels = assign_labels(header, counts)
    if labels is None:
        if designated and assign_labels(header[1:], counts) is not None:
            raise NotConformant.of([key_label_problem(lines[0])])
        values = ", ".join(map(str, raw[0].values))
        raise NotConformant(
            label_count_problem(len(header), counts),
            lines[0].number,
            comment_column(lines[0].text),
            hint=f"labels: {shorten(', '.join(header))}; values of the first row (line {raw[0].line}): "
            f"{shorten(values)}",
        )
    column_labels, per_item = labels
    columns = [[row.values[k] for row in rows] for k in range(len(column_labels))]
    if any(labels_union(column[0], cells) for column, cells in zip(column_labels, columns, strict=True)):
        raise NotConformant("a union header", lines[0].number)  # parse_union_table decides
    return Table(column_labels, rows, per_item)


def key_label_problem(line: Line) -> Problem:
    """A header whose labels would fit with the first one left out: a label for the
    ``[KEY]`` column, which takes none (D39)."""
    label = (line.header or [""])[0]
    start, length = label_spans(line.text)[0]
    reason = f'label 1 ("{label}") labels the [KEY] column, which takes no label'
    return Problem(reason, line.number, start, length, f'remove "{label}" and its comma')


def label_count_problem(labels: int, counts: list[int]) -> str:
    """Say how many labels a header may have, for messages."""
    allowed = sorted({sum(counts), len(counts)})
    return f"the header has {plural(labels, 'label')}, the rows need {' or '.join(map(str, allowed))}"


def labels_union(label: str, cells: list[Cell]) -> bool:
    """True for a label like ``.cfg.digital pin`` above ``.cfg.type = ...`` cells.

    Such a header labels a union member's items, also when it happens to fit the
    one-label-per-column reading (a member with a single item).
    """
    words = label.split()
    if len(words) < 2:
        return False
    prefixes = set()
    for cell in cells:
        match = TYPED_DESIGNATOR_RE.match(cell) if isinstance(cell, str) else None
        if match is None:
            return False
        prefixes.add(compact(match[1]))
    return any(words[0] == prefix or words[0].startswith(prefix + ".") for prefix in prefixes)


def assign_labels(header: list[str], counts: list[int]) -> tuple[list[list[str]], bool] | None:
    """Split the header labels over the columns, or return None if they do not fit.

    Every column gets one label, or every nested-list column gets one label per item
    (``counts``). The ``[KEY]`` of designated rows takes no label (D39), so a count
    never fits two readings with different columns.
    """
    for per_item in (False, True):
        sizes = counts if per_item else [1] * len(counts)
        if len(header) == sum(sizes):
            labels = iter(header)
            return [[next(labels) for _ in range(size)] for size in sizes], per_item
    return None


def compact(text: str) -> str:
    return "".join(text.split())


def parse_typed_cell(value: str) -> TypedCell | None:
    """Parse ``.cfg.digital = { a, b }``, or return None."""
    match = TYPED_DESIGNATOR_RE.match(value)
    parts = braced_items(value[match.end() :].strip()) if match else None
    if match is None or parts is None or "" in parts:
        return None
    items = [parse_union_item(part) for part in parts]
    if None in items:
        return None
    return TypedCell(compact(match[1]), compact(match[2]), [item for item in items if item is not None])


def parse_union_item(item: str) -> UnionItem | None:
    """Parse an item of a union member: plain text, or ``.member = { a, b }`` with plain
    items; None for other designated items and deeper nesting."""
    if not uses_designator(item):
        return item
    match = STRUCT_ITEM_RE.match(item)
    inner = parse_value(item[match.end() :].strip()) if match else None
    if match is None or not isinstance(inner, NestedList):
        return None
    return DesignatedCell(compact(match[1]), inner)


@dataclass
class UnionHeader:
    """One header line of a table with a union column, split over its columns."""

    labels: list[list[str]]  # per column; empty for the union column
    word: str  # ".cfg.digital" (one type) or ".cfg" (every type without its own header)
    items: list[str]  # the labels of the union member's items
    line: int = 0  # 1-based line in the file, for messages
    text: str = ""  # the line, to locate problems in it


def split_union_header(
    line: Line, counts: list[int], union: int, prefix: str, skip: int = 0
) -> UnionHeader | Problem:
    """Split a header line over the columns; the union column takes what is left.

    The union column's first label starts with ``.cfg.type`` or ``.cfg``, which sits
    above the designator, followed by the label of the first item. Returns why not,
    if the line does not fit. ``skip`` leaves out labels at the start, to find a label
    for the ``[KEY]`` column.
    """
    header = line.header or []
    before = skip + sum(counts[:union])
    count = len(header) - before - sum(counts[union + 1 :])
    if count < 1:
        reason = f"the header has {plural(len(header), 'label')}, too few for the columns"
        return Problem(reason, line.number, comment_column(line.text))
    word, _, first = header[before].partition(" ")
    first = first.strip()
    member = word[len(prefix) :]
    start, length = label_spans(line.text)[before]
    if not word.startswith(prefix) or (member and not MEMBER_RE.match(member)):
        reason = (
            f'label {before + 1} should start with "{prefix}.type" or "{prefix}" above the union '
            f'column, not "{header[before]}"'
        )
        hint = f'start it with "{prefix}" for every type, e.g. "{prefix} {header[before]}"'
        return Problem(reason, line.number, start, length, hint)
    if not first:
        reason = f'label {before + 1} has no label for the first item after "{word}"'
        return Problem(reason, line.number, start, length, f'add the first item\'s label after "{word}"')
    sizes = [count if k == union else size for k, size in enumerate(counts)]
    labels = iter(header[skip:])
    columns = [[next(labels) for _ in range(size)] for size in sizes]
    columns[union] = []
    items = [first, *header[before + 1 : before + count]]
    return UnionHeader(columns, word, items, line.number, line.text)


def split_union_headers(
    headers: list[Line], counts: list[int], union: int, prefix: str, designated: bool
) -> list[UnionHeader]:
    """Split every header line; all must agree on the labels outside the union column.

    In designated tables, a line that fits only without its first label labels the
    ``[KEY]`` column, which takes none (D39).
    """
    parts: list[UnionHeader] = []
    for line in headers:
        part = split_union_header(line, counts, union, prefix)
        if isinstance(part, Problem):
            keyed = split_union_header(line, counts, union, prefix, skip=1)
            if designated and isinstance(keyed, UnionHeader):
                part = key_label_problem(line)
            raise NotConformant.of([part])
        if parts and outer_key(part) != outer_key(parts[0]):
            reason = (
                "this header line labels the other columns differently from the first one "
                f"(line {parts[0].line})"
            )
            raise NotConformant(reason, line.number, comment_column(line.text))
        parts.append(part)
    return parts


def label_key(labels: list[str]) -> tuple[str, ...]:
    """Labels as they are compared: the spaces inside a label do not count."""
    return tuple(" ".join(label.split()) for label in labels)


def outer_key(header: UnionHeader) -> tuple[tuple[str, ...], ...]:
    """The labels of a header line outside the union column, as they are compared."""
    return tuple(map(label_key, header.labels))


def group_union(
    headers: list[UnionHeader], cells: list[TypedCell], rows: list[Row], prefix: str, union: int
) -> UnionColumn:
    """Give every row the item labels of its type, or of the header without a type.

    Raises NotConformant if a type has two different headers, a header has a
    different number of item labels than its rows have items (a nested struct takes
    one label per item), or for every row without a header or with other nested
    structs than an earlier row of its group.
    """
    by_type: dict[str, UnionHeader] = {}
    for header in headers:
        known = by_type.setdefault(header.word[len(prefix) :], header)
        if label_key(known.items) != label_key(header.items):
            reason = f"a second header line for {header.word} with different labels (line {known.line})"
            raise NotConformant(reason, header.line, comment_column(header.text))
    groups: list[list[str]] = []
    keys: list[tuple[str, ...]] = []

    def group_of(items: list[str]) -> int:
        if label_key(items) not in keys:
            groups.append(items)
            keys.append(label_key(items))
        return keys.index(label_key(items))

    header_groups = [(header.word, group_of(header.items)) for header in headers]
    row_groups = []
    shapes: dict[int, tuple[tuple[tuple[str | int, ...], ...], int]] = {}  # per group: shape, line
    problems: list[Problem] = []
    for cell, row in zip(cells, rows, strict=True):
        header = by_type.get(cell.member, by_type.get(""))
        if header is None:
            reason = f'no header line for {cell.designator} (or one for "{prefix}")'
            problems.append(row_problem(reason, row, union, len(problems)))
            continue
        if len(header.items) != cell.label_count:
            raise NotConformant(
                f"this header line has {plural(len(header.items), 'label')} for the items of {header.word}, "
                f"its rows have {cell.label_count} (as on line {row.line})",
                header.line,
                comment_column(header.text),
            )
        group = group_of(header.items)
        shape, line = shapes.setdefault(group, (cell.shape, row.line))
        if shape != cell.shape:
            reason = f"this row's nested structs differ from those of row {line} with the same labels"
            problems.append(row_problem(reason, row, union, len(problems)))
        row_groups.append(group)
    if problems:
        raise NotConformant.of(problems)
    return UnionColumn(union, groups, row_groups, header_groups)


def typed_column(rows: list[Row], column: int) -> list[TypedCell] | None:
    """The column's cells if every row picks a union member there, else None."""
    typed = []
    for row in rows:
        value = row.values[column]
        cell = parse_typed_cell(value) if isinstance(value, str) else None
        if cell is None:
            return None
        typed.append(cell)
    return typed


def parse_union_table(lines: list[Line]) -> Table:
    """Parse a table with a union column: header lines (the first line is one) and rows.

    Exactly one column holds ``.cfg.type = { ... }`` in every row, with the same
    ``.cfg``. Header lines may repeat and sit anywhere between the rows; each labels
    every column and, per item, the union member of its type.
    """
    rows = [line.row for line in lines if line.row is not None]
    headers = [line for line in lines if line.header is not None]
    if lines[0].header is None:
        raise missing_header(lines[0])
    if not rows:
        raise NotConformant("the table has no rows", lines[0].number, comment_column(lines[0].text))
    check_rows(rows)
    union_columns = []
    looks: list[NoUnionColumn] = []  # columns that look like union columns but are not
    for k in range(len(rows[0].values)):
        typed = typed_column(rows, k)
        if typed is not None:
            union_columns.append((k, typed))
        elif (problem := union_look_problem(rows, k, [line.header or [] for line in headers])) is not None:
            looks.append(problem)
    if not union_columns:
        raise looks[0] if looks else NoUnionColumn("")
    if len(union_columns) > 1:
        second = union_columns[1][0]
        raise NotConformant.of(
            [
                row_problem(
                    f"columns {union_columns[0][0] + 1} and {second + 1} both pick union members; "
                    "only one column may",
                    rows[0],
                    second,
                    0,
                )
            ]
        )
    union, typed = union_columns[0]
    prefix = typed[0].prefix
    problems: list[Problem] = []
    for row, cell in zip(rows, typed, strict=True):
        if cell.prefix != prefix:
            first = f"the first row (line {rows[0].line})"
            reason = f"this row picks a member of {cell.prefix}, {first} one of {prefix}"
            problems.append(row_problem(reason, row, union, len(problems)))
    if problems:
        raise NotConformant.of(problems)
    with_union = [
        Row(
            row.designator,
            [*row.values[:union], cell, *row.values[union + 1 :]],
            row.comment,
            row.line,
            row.text,
        )
        for row, cell in zip(rows, typed, strict=True)
    ]
    parsed = parse_cells(with_union)
    counts = [item_count(cell) for cell in parsed[0].values]
    designated = parsed[0].designator is not None
    parts = split_union_headers(headers, counts, union, prefix, designated)
    grouped = group_union(parts, typed, parsed, prefix, union)
    return Table(parts[0].labels, parsed, per_item=True, union=grouped)


def union_look_problem(rows: list[Row], column: int, headers: list[list[str]]) -> NoUnionColumn | None:
    """If every row has ``.cfg.type = ...`` in the column and a header label starts with
    ``.cfg`` (and labels an item), say which rows are not supported union members."""
    values = [row.values[column] for row in rows]
    if not any(labels_union(label, values) for header in headers for label in header):
        return None
    reason = (
        f"value {column + 1} is not a supported union member: it needs braces, and its items "
        'must be plain values or ".member = { a, b }" with plain items'
    )
    problems: list[Problem] = []
    for row, value in zip(rows, values, strict=True):
        if parse_typed_cell(str(value)) is None:
            problems.append(row_problem(reason, row, column, len(problems)))
    return NoUnionColumn.of(problems) if problems else None


# --------------------------------------------------------------------------- layout


def tab_stop(column: int, width: int = DEFAULT_TAB_WIDTH) -> int:
    """The first tab stop at or after ``column`` (a column on a stop is kept)."""
    return -(-column // width) * width


def stop_after(column: int, width: int = DEFAULT_TAB_WIDTH) -> int:
    """The first tab stop after ``column``: text ending there keeps at least one space."""
    return tab_stop(column + 1, width)


def pad(text: str, column: int) -> str:
    return text + " " * (column - len(text))


def render_list_column(lists: list[NestedList]) -> list[str]:
    """Render ``{ a, b }`` cells with each item padded to the widest item in its position."""
    widths = [max(len(cells.items[k]) for cells in lists) for k in range(len(lists[0].items))]
    last = len(widths) - 1
    return [
        "{ "
        + " ".join(
            pad(item + ("," if k < last else ""), width + (k < last))
            for k, (item, width) in enumerate(zip(cells.items, widths, strict=True))
        )
        + " }"
        for cells in lists
    ]


def render_column(
    cells: list[Cell], labels: list[str], start: int, tab_width: int, per_item: bool
) -> tuple[list[str], str]:
    """Render one column's cells starting at ``start``, and its header text.

    A designator shared by the column (``.config = ``) leads every cell. With
    per-item labels, braced cells are laid out like rows of their own; otherwise
    nested lists get their items aligned and one space inside each brace.
    """
    designator = cells[0].designator if isinstance(cells[0], DesignatedCell) else None
    values = [cell.value if isinstance(cell, DesignatedCell) else cell for cell in cells]
    if per_item and isinstance(values[0], NestedList | Member):
        return render_braced_rows(designator, values, labels, start, tab_width)
    prefix = ""
    if designator is not None:
        eq_col = stop_after(start + len(designator), tab_width) if per_item else start + len(designator) + 1
        prefix = pad(designator, eq_col - start) + "= "
    if isinstance(values[0], NestedList):
        texts = render_list_column([value for value in values if isinstance(value, NestedList)])
    else:
        texts = render_values(values, start + len(prefix), tab_width)
    return [prefix + text for text in texts], labels[0]


def split_item(item: str) -> tuple[str | None, str]:
    """Split ``.get.digital = x`` into its designator and value; plain items have none."""
    match = ITEM_DESIGNATOR_RE.match(item)
    return (match[1].strip(), item[match.end() :]) if match else (None, item)


def align_item_designators(items: list[str], start: int, tab_width: int) -> list[str]:
    """Put "=" of designated items on the tab stop after the widest designator."""
    parts = [split_item(item) for item in items]
    designators = [designator for designator, _ in parts if designator is not None]
    if not designators or len(designators) < len(parts):
        return items
    eq_col = stop_after(start + max(map(len, designators)), tab_width)
    return [pad(designator or "", eq_col - start) + "= " + value for designator, value in parts]


def render_braced_rows(
    designator: str | None, values: list[Value], labels: list[str], start: int, tab_width: int
) -> tuple[list[str], str]:
    """Lay out braced cells like table rows, for headers that label every item.

    ``.config = {`` follows the row rules: "=" on the tab stop after the designator,
    then "= {" and the first item on the next tab stop. Items start on tab stops;
    commas, "}" and the "=" of designated items (``.get.digital = x``) sit on the
    tab stop after the widest entry, label included. Labels sit
    above their items; a first label that starts with the column's designator
    (``.config is_used``) puts that word above the designator.
    """
    rows = [
        value.items if isinstance(value, NestedList) else [f"{value.designator} = {value.value}"]
        for value in values
    ]
    lines = [""] * len(rows)
    header = ""
    first_label = labels[0]
    brace_col = start
    if designator is not None:
        eq_col = stop_after(start + len(designator), tab_width)
        lines = [pad(designator, eq_col - start) + "= "] * len(rows)
        brace_col = eq_col + len("= ")
        word, _, rest = first_label.partition(" ")
        if word == designator and rest.strip():
            header, first_label = word, rest.strip()
    lines = [pad(line, brace_col - start) + "{" for line in lines]
    item_col = tab_stop(brace_col + len("{ "), tab_width)
    lines, header, end = place_items(
        lines, header, rows, [first_label, *labels[1:]], item_col, start, tab_width
    )
    return [pad(line, end - start) + "}" for line in lines], header


def place_items(
    lines: list[str],
    header: str,
    rows: list[list[UnionItem]],
    labels: list[str],
    item_col: int,
    start: int,
    tab_width: int,
) -> tuple[list[str], str, int]:
    """Append the items of braced cells to ``lines`` and their labels to ``header``.

    The first item goes to ``item_col``; ``lines`` and ``header`` start at ``start``.
    Commas sit on the tab stop after the widest entry, label included, and the
    next item two columns later. A nested struct (``.value_1 = { a, b }``, the same in
    every row) takes one label per item and is laid out like a braced row. Returns the
    lines, the header and the column for "}".
    """
    sizes = [item_count(item) for item in rows[0]] if rows else [1] * len(labels)
    end = item_col
    used = 0
    for k, size in enumerate(sizes):
        texts, label = render_items([row[k] for row in rows], labels[used : used + size], item_col, tab_width)
        used += size
        end = stop_after(item_col + max([len(label), *map(len, texts)]), tab_width)
        lines = [pad(line, item_col - start) + text for line, text in zip(lines, texts, strict=True)]
        header = pad(header, item_col - start) + label
        if k < len(sizes) - 1:
            lines = [pad(line, end - start) + "," for line in lines]
            header = pad(header, end - start) + ","
            item_col = end + len(", ")
    return lines, header, end


def render_items(
    items: list[UnionItem], labels: list[str], start: int, tab_width: int
) -> tuple[list[str], str]:
    """Render the items in one position of braced cells, and their header text."""
    structs = [item for item in items if isinstance(item, DesignatedCell)]
    if structs:
        values: list[Value] = [item.value for item in structs]
        return render_braced_rows(structs[0].designator, values, labels, start, tab_width)
    texts = [item for item in items if isinstance(item, str)]
    return align_item_designators(texts, start, tab_width), labels[0]


def render_union_column(
    cells: list[TypedCell], union: UnionColumn, start: int, tab_width: int
) -> tuple[list[str], list[str]]:
    """Render a union column like braced rows, and its text in every header line.

    ``.cfg.type = {`` follows the row rules for every type. The items of each group
    (types with the same labels) are aligned among themselves, and "}" sits on the
    widest group's stop, so the columns after it line up again.
    """
    words = [cell.designator for cell in cells] + [word for word, _ in union.headers]
    eq_col = stop_after(start + max(map(len, words)), tab_width)
    brace_col = eq_col + len("= ")
    item_col = tab_stop(brace_col + len("{ "), tab_width)
    texts = [""] * len(cells)
    headers: list[str] = []
    ends = []
    for group, labels in enumerate(union.groups):
        members = [r for r, g in enumerate(union.row_groups) if g == group]
        items = [cells[r].items for r in members]
        lines, header, end = place_items([""] * len(items), "", items, labels, item_col, item_col, tab_width)
        for r, line in zip(members, lines, strict=True):
            texts[r] = line
        headers.append(header)
        ends.append(end)
    close_col = max(ends)
    rows = [
        pad(pad(pad(cell.designator, eq_col - start) + "= {", item_col - start) + text, close_col - start)
        + "}"
        for cell, text in zip(cells, texts, strict=True)
    ]
    return rows, [pad(word, item_col - start) + headers[group] for word, group in union.headers]


def render_values(values: list[Value], start: int, tab_width: int) -> list[str]:
    """Render plain values as they are, and ``{ .member = value }`` cells aligned.

    Members are aligned among themselves: "=" one space or more after the widest
    designator on a tab stop, "}" on the tab stop after the widest value.
    """
    members = [value for value in values if isinstance(value, Member)]
    if not members:
        return [str(value) for value in values]
    eq_col = stop_after(start + len("{ ") + max(len(m.designator) for m in members), tab_width)
    brace_col = stop_after(eq_col + len("= ") + max(len(m.value) for m in members), tab_width)
    return [
        pad(pad("{ " + m.designator, eq_col - start) + "= " + m.value, brace_col - start) + "}"
        for m in members
    ]


def layout_table(table: Table, base: int, tab_width: int) -> tuple[list[str], list[str]]:
    """Return the aligned header lines and the aligned rows."""
    indent = " " * base

    eq_col = base
    if table.designated:
        lead = max(len(row.designator or "") for row in table.rows)
        eq_col = stop_after(base + lead, tab_width)
        first_col = tab_stop(eq_col + len(DESIGNATED_LEAD), tab_width)
    else:
        # "{" stays on the base indentation; the first value goes on the next tab stop
        # that also leaves room for "// " before the header's first label.
        first_col = tab_stop(base + len(HEADER_LEAD), tab_width)

    # Columns are laid out left to right: a column's start decides its inner alignment.
    starts: list[int] = []
    commas: list[int] = []
    columns: list[list[str]] = []
    headers: list[list[str]] = []  # per column: its text in every header line
    start = first_col
    for k, labels in enumerate(table.labels):
        values = [row.values[k] for row in table.rows]
        if table.union is not None and k == table.union.column:
            typed = [value for value in values if isinstance(value, TypedCell)]
            cells, texts = render_union_column(typed, table.union, start, tab_width)
        else:
            cells, header = render_column(values, labels, start, tab_width, table.per_item)
            texts = [header] * table.header_count
        end = stop_after(start + max(map(len, [*texts, *cells])), tab_width)
        starts.append(start)
        columns.append(cells)
        headers.append(texts)
        if k < len(table.labels) - 1:
            commas.append(end)
            start = end + len(", ")
    brace_col = end

    def render(lead: str, cells: list[str]) -> str:
        line = lead
        for k, cell in enumerate(cells):
            line = pad(line, starts[k]) + cell
            if k < len(commas):
                line = pad(line, commas[k]) + ","
        return line

    header_lead = indent + "//"
    bodies = []
    for r, row in enumerate(table.rows):
        lead = pad(indent + row.designator, eq_col) + "= {" if row.designator else indent + "{"
        bodies.append(pad(render(lead, [cells[r] for cells in columns]), brace_col) + ROW_END)

    # Trailing comments start on a shared tab stop, at least one space after "},".
    comment_col = stop_after(max(map(len, bodies)), tab_width)
    rows = [
        pad(body, comment_col) + row.comment if row.comment else body
        for body, row in zip(bodies, table.rows, strict=True)
    ]
    lines = [render(header_lead, [texts[h] for texts in headers]) for h in range(table.header_count)]
    return lines, rows


# --------------------------------------------------------------------------- like lines
# Regions without a table whose lines follow one schema (D43, D47, D49): assignments,
# "#define"s, calls of one function, one-line "if"s, or struct members (D54-D59). The
# "\" of multi-line macros are aligned per macro (D60-D63).


@dataclass
class LikeLine:
    """A line cut where the lines of its region line up: at "=", a define's value, the
    commas and ")" of a call, the braces after ``if (...)``, or a member's name and
    bitfield width."""

    schema: tuple[str | int, ...]  # the lines of a region are aligned only if it is the same
    # the first leads the line, each other one starts on a tab stop; a member's are its
    # type, the "*"s that hang before its name, its name and arrays, and its width or ""
    parts: list[str]
    end: str = ""  # the ";" or "," that ends the line, or ""
    comment: str = ""  # trailing "// ..." or "/* ... */" comment, or ""


def cut_comment(text: str) -> tuple[str, str] | None:
    """Split a stripped line into its code and its trailing comment, if any; None if a
    literal or block comment does not end on the line, or the line continues ("\\")."""
    if text.endswith("\\"):
        return None
    for match in CODE_TOKEN_RE.finditer(text):
        token = match["token"]
        if token == LINE_COMMENT or (match[0].startswith("/*") and match.end() == len(text) and not token):
            return text[: match.start()].rstrip(), text[match.start() :]
        if token in UNTERMINATED:
            return None
    return text, ""


def top_level_tokens(code: str) -> list[re.Match[str]] | None:
    """The tokens outside of brackets, and the outermost brackets themselves; None if the
    brackets do not match."""
    stack: list[str] = []  # the closers still expected
    tokens = []
    for match in CODE_TOKEN_RE.finditer(code):
        token = match["token"]
        if token is None:  # a whole literal or block comment
            continue
        if token in CLOSERS and (not stack or stack.pop() != token):
            return None
        if not stack:
            tokens.append(match)
        if token in OPENERS:
            stack.append(OPENERS[token])
    return None if stack else tokens


def parse_like_line(content: str) -> LikeLine | None:
    """Cut one line of code by the first schema it fits; None if it fits none."""
    text = content.strip()
    cut = cut_comment(text)
    if cut is None:
        return None
    code, comment = cut
    if code.startswith("#"):
        define = DEFINE_RE.match(code)
        if define is None:
            return None
        return LikeLine(("define",), [f"{define[1]} {define[2]}", define[3]], comment=comment)
    tokens = top_level_tokens(code)
    if not tokens:
        return None
    end = ""
    if tokens[-1][0] in LINE_ENDS and tokens[-1].end() == len(code):
        end = tokens.pop()[0]
        code = code[:-1].rstrip()
    if any(token[0] in LINE_ENDS for token in tokens):  # several statements or entries
        return None
    cells = (
        split_if(code, tokens, end)
        or split_call(code)
        or split_assignment(code, tokens)
        or (split_member(code, tokens) if end == ";" else None)
    )
    return None if cells is None else LikeLine(*cells, end, comment)


Cut = tuple[tuple[str | int, ...], list[str]]  # a line's schema and parts


def split_if(code: str, tokens: list[re.Match[str]], end: str) -> Cut | None:
    """``if (...) { ... }`` without "else"; the condition and the body stay as written."""
    if not IF_RE.match(code) or end or [token[0] for token in tokens] != ["(", ")", "{", "}"]:
        return None
    _, closing, brace, last = (token.start() for token in tokens)
    if code[closing + 1 : brace].strip() or last != len(code) - 1:
        return None
    return ("if",), [code[: closing + 1], f"{{ {code[brace + 1 : last].strip()}".rstrip(), "}"]


def split_call(code: str) -> Cut | None:
    """``name(a, b)`` with two or more arguments; the name is part of the schema."""
    call = CALL_RE.match(code)
    if call is None or KEYWORD_RE.match(code):
        return None
    split = split_braced(code[call.end() - 1 :])
    if split is None or call.end() + split[0] != len(code):
        return None
    arguments = split[1]
    if len(arguments) < 2 or "" in arguments:
        return None
    first, *rest = arguments
    return ("call", compact(call[1]), len(arguments)), [
        code[: call.end()] + first,
        *(f", {a}" for a in rest),
        ")",
    ]


def split_assignment(code: str, tokens: list[re.Match[str]]) -> Cut | None:
    """``x = value``, also with a compound operator, a declaration or a designator."""
    operator = next((token for token in tokens if token[0] in ASSIGNMENTS), None)
    if operator is None or KEYWORD_RE.match(code):
        return None
    target, value = code[: operator.start()].rstrip(), code[operator.end() :].lstrip()
    if not target or not value or any(token[0] in ":?" for token in tokens[: tokens.index(operator)]):
        return None
    return ("assignment",), [target, f"{operator[0]} {value}"]


def split_member(code: str, tokens: list[re.Match[str]]) -> Cut | None:
    """A struct member, ``type name;`` (D54, D57): the name is the last word before its
    arrays, bitfield width and ";", the type all before it. The "*"s right before the name
    hang to its left, but a ``*const`` there stays with the type, as in clang-format
    (D55, D59). Function pointers, several names and unnamed bitfields do not fit."""
    if KEYWORD_RE.match(code):
        return None
    head, width = code, ""
    colon = next((token for token in tokens if token[0] == ":"), None)
    if colon is not None:
        head, width = code[: colon.start()].rstrip(), code[colon.end() :].strip()
        tokens = [token for token in tokens if token.start() < colon.start()]
    stop = len(head)  # the arrays start here
    while len(tokens) >= 2 and tokens[-1][0] == "]" and tokens[-1].end() == stop and tokens[-2][0] == "[":
        stop = len(code[: tokens[-2].start()].rstrip())
        tokens = tokens[:-2]
    name = NAME_END_RE.search(code, 0, stop)
    if name is None or (colon is not None and not width):
        return None
    tokens = [token for token in tokens if token.start() < name.start()]
    if any(token[0] not in "()[]" for token in tokens):
        return None
    masked, last = "", 0  # the type without what is inside its brackets
    for opener, closer in zip(tokens[::2], tokens[1::2], strict=True):
        masked += code[last : opener.end()]
        last = closer.start()
    masked = (masked + code[last : name.start()]).strip()
    stars = HANGING_STARS_RE.search(masked)
    hang = "*" * stars[0].count("*") if stars else ""
    if not MEMBER_TYPE_RE.match(masked[: stars.start()].rstrip() if stars else masked):
        return None
    prefix = code[: name.start()].rstrip()
    if stars:
        prefix = HANGING_STARS_RE.sub("", prefix).rstrip()
    return ("member",), [prefix, hang, code[name.start() : len(head)], width]


def member_problems(rows: dict[int, LikeLine], contents: list[str], number: int) -> list[Problem]:
    """A member without a ``/**< ... */`` comment, or with another kind (D56, D64);
    ``number`` is the 1-based line of ``contents[0]``."""
    problems = []
    for k, row in rows.items():
        content = contents[k]
        if not row.comment:
            column = len(content.rstrip())
            problems.append(
                Problem(
                    "member without a /**< ... */ comment",
                    number + k,
                    column - 1,
                    hint='add "/**< ... */" after ";"',
                )
            )
        elif not MEMBER_COMMENT_RE.match(row.comment):
            column = content.rindex(row.comment)
            problems.append(
                Problem(
                    "member comment is not /**< ... */",
                    number + k,
                    column,
                    len(row.comment),
                    hint='write "/**< ... */"',
                )
            )
    return problems


def ends_match(lines: list[LikeLine]) -> bool:
    """Whether the lines end alike: all with ";", all with ",", or all with neither, which
    an assignment cannot. The last entry of a list may lack its ","."""
    ends = [line.end for line in lines]
    if set(ends[:-1]) == {","}:
        return ends[-1] in ("", ",")
    return len(set(ends)) == 1 and (ends[0] != "" or lines[0].schema != ("assignment",))


def is_comment_line(text: str) -> bool:
    """Whether a stripped line is one whole comment."""
    cut = cut_comment(text)
    return cut is not None and not cut[0] and bool(cut[1])


def macro_spans(contents: list[str]) -> list[range] | None:
    """The lines of each multi-line macro, from its "#" line to the first one that does
    not end with "\\"; None if one does not end in the region."""
    spans = []
    k = 0
    while k < len(contents):
        if contents[k].lstrip().startswith("#") and continues(contents[k]):
            end = next((j for j in range(k + 1, len(contents)) if not continues(contents[j])), None)
            if end is None:
                return None
            spans.append(range(k, end + 1))
            k = end
        k += 1
    return spans


def continues(content: str) -> bool:
    """Whether a line without its line ending continues on the next one."""
    return content.rstrip().endswith("\\")


def align_macro(lines: list[str], tab_width: int) -> list[str]:
    """Put the "\\" of a multi-line macro on the tab stop after its widest line, the last
    one left out, as clang-format's AlignEscapedNewlines: Left (D60). Nothing else of it
    changes (D62)."""
    bodies = [split_eol(line)[0].rstrip()[:-1].rstrip() for line in lines[:-1]]
    widths = [len(body.expandtabs(tab_width)) for body in bodies]
    column = stop_after(max(widths), tab_width)
    return [
        body + " " * (column - width) + "\\" + split_eol(line)[1]
        for body, width, line in zip(bodies, widths, lines, strict=False)
    ] + lines[-1:]


def align_like_lines(
    lines: list[str], base: int, tab_width: int, number: int
) -> tuple[list[str], list[tuple[int, bool]]] | None:
    """Align a region's line groups: its lines of code if they all follow one schema, and
    each multi-line macro (D61, D63). Also return the index of each group's first line and
    whether aligning it changed anything. None if the region has no group.

    The lines of code are no group if they do not follow one schema, or if there is only
    one (D48); they are then left unchanged. Members without a ``/**< ... */`` comment
    raise NotConformant (D56); ``number`` is the 1-based line of ``lines[0]``.
    """
    contents = [split_eol(line)[0] for line in lines]
    spans = macro_spans(contents)
    if spans is None:
        return None
    out = list(lines)
    groups = []
    in_macros = {k for span in spans for k in span}
    group = align_lines_of_code(lines, contents, in_macros, base, tab_width, number)
    if group is not None:
        aligned, first = group
        changed = any(out[k] != text for k, text in aligned.items())
        for k, text in aligned.items():
            out[k] = text
        groups.append((first, changed))
    for span in spans:
        aligned_macro = align_macro(lines[span.start : span.stop], tab_width)
        groups.append((span.start, aligned_macro != lines[span.start : span.stop]))
        out[span.start : span.stop] = aligned_macro
    return (out, sorted(groups)) if groups else None


def align_lines_of_code(
    lines: list[str], contents: list[str], skip: set[int], base: int, tab_width: int, number: int
) -> tuple[dict[int, str], int] | None:
    """Align the lines of a region, except those in ``skip``, if all their lines of code
    follow one schema: return the new lines by index, and the index of the first line of
    code. None if they do not, or if there is only one (D48).

    Blank lines and comment lines between them are kept, and do not split the group
    (D45). Lines get the indentation of the "off" marker, except "#define"s and the
    comments between them, which start in the first column (D52).
    """
    parsed: dict[int, LikeLine] = {}
    schema = None
    for k, content in enumerate(contents):
        text = content.strip()
        if k in skip or not text or is_comment_line(text):
            continue
        line = parse_like_line(content)
        if line is None or (schema is not None and line.schema != schema):
            return None
        schema = line.schema
        parsed[k] = line
    rows = list(parsed.values())
    if len(rows) < 2 or not ends_match(rows):
        return None
    if schema == ("member",) and (problems := member_problems(parsed, contents, number)):
        raise NotConformant.of(problems)

    indent = "" if schema == ("define",) else " " * base
    layout = layout_members if schema == ("member",) else layout_parts
    bodies = layout(rows, indent, tab_width)
    bodies = [body + row.end for body, row in zip(bodies, rows, strict=True)]
    column = stop_after(max(map(len, bodies)), tab_width)
    aligned = iter(
        pad(body, column) + row.comment if row.comment else body
        for body, row in zip(bodies, rows, strict=True)
    )
    out = {}
    for k, (line, content) in enumerate(zip(lines, contents, strict=True)):
        if k in skip:
            continue
        text = content.strip()
        if k in parsed:
            text = next(aligned)
        elif text:
            text = indent + text
        out[k] = text + split_eol(line)[1]
    return out, next(iter(parsed))


def layout_parts(rows: list[LikeLine], indent: str, tab_width: int) -> list[str]:
    """Each part of the lines on the tab stop after the widest text before it."""
    bodies = [indent + row.parts[0] for row in rows]
    for part in range(1, len(rows[0].parts)):
        column = stop_after(max(map(len, bodies)), tab_width)
        bodies = [pad(body, column) + row.parts[part] for body, row in zip(bodies, rows, strict=True)]
    return bodies


def layout_members(rows: list[LikeLine], indent: str, tab_width: int) -> list[str]:
    """The names on the tab stop after the widest type, their "*"s hanging before them
    (D55); a bitfield's ":" on the stop after the widest name, one space before its width
    (D57). Members without a width end at their name."""
    types = [indent + row.parts[0] for row in rows]
    widest = max(len(text) + len(row.parts[1]) for text, row in zip(types, rows, strict=True))
    column = stop_after(widest, tab_width)
    bodies = [
        pad(text, column - len(row.parts[1])) + row.parts[1] + row.parts[2]
        for text, row in zip(types, rows, strict=True)
    ]
    if any(row.parts[3] for row in rows):
        column = stop_after(max(map(len, bodies)), tab_width)
        bodies = [
            f"{pad(body, column)}: {row.parts[3]}" if row.parts[3] else body
            for body, row in zip(bodies, rows, strict=True)
        ]
    return bodies


# --------------------------------------------------------------------------- regions


def is_blank(line: str) -> bool:
    return not split_eol(line)[0].strip()


def format_region(
    lines: list[str], base: int, tab_width: int, number: int
) -> tuple[list[str], list[Problem]]:
    """Align the table between two markers; raise NotConformant if it is not a
    conformant table. ``number`` is the 1-based line of ``lines[0]`` in the file.
    Also return what the layout corrected (D34), in line order.

    Blank lines are allowed after the first row, also around header lines that
    repeat between rows; they are kept, emptied. Blank lines in the header lines at
    the top and after the last row are removed.
    """
    if not lines:
        raise NotConformant("the region is empty", number - 1)
    kinds = ["blank" if is_blank(line) else "header" if is_header(line) else "row" for line in lines]
    first_row = kinds.index("row") if "row" in kinds else len(kinds)
    last = max((k for k, kind in enumerate(kinds) if kind != "blank"), default=-1)
    removed = [k for k, kind in enumerate(kinds) if kind == "blank" and not first_row < k < last]
    kept = [k for k, kind in enumerate(kinds) if kind != "blank"]
    if not kept:
        raise NotConformant("the region is empty", number - 1)
    table = parse_table([lines[k] for k in kept], [number + k for k in kept])
    headers, rows = layout_table(table, base, tab_width)
    formatted = {"header": iter(headers), "row": iter(rows)}
    where = {k: 'before "clang-format on"' if k > last else "before the first row" for k in removed}
    fixes = [Problem(f"formatting removes this blank line {where[k]}", number + k) for k in removed]
    out = [
        ("" if kind == "blank" else next(formatted[kind])) + split_eol(line)[1]
        for k, (line, kind) in enumerate(zip(lines, kinds, strict=True))
        if k not in where
    ]
    return out, sorted([*fixes, *table.fixes], key=lambda fix: (fix.line, fix.column or 0))


def is_header(line: str) -> bool:
    """A comment line; whether it is a valid header is decided when the table is parsed."""
    return HEADER_RE.match(split_eol(line)[0]) is not None


def format_source(text: str, tab_width: int = DEFAULT_TAB_WIDTH) -> str:
    """Format every ``clang-format off/on`` region in ``text``."""
    return align_tables(text, tab_width)[0]


def align_tables(text: str, tab_width: int = DEFAULT_TAB_WIDTH) -> tuple[str, list[TableInfo]]:
    """Format every region; also return the conformant tables found."""
    formatted, tables, _ = align_regions(text, tab_width)
    return formatted, tables


def align_regions(
    text: str, tab_width: int = DEFAULT_TAB_WIDTH, tables_only: bool = False
) -> tuple[str, list[TableInfo], list[Skipped]]:
    """Format every region; also return the conformant tables found and the regions
    left unchanged, with the reason. Groups of like lines are among the tables;
    ``tables_only`` leaves them unchanged."""
    lines = LINE_RE.findall(text)
    out: list[str] = []
    tables: list[TableInfo] = []
    skipped: list[Skipped] = []
    switched_off = switched_off_lines(lines) if "aligny" in text else set()
    i = 0
    while i < len(lines):
        off = OFF_RE.match(lines[i])
        if off is None or i in switched_off:
            out.append(lines[i])
            i += 1
            continue
        end = next((j for j in range(i + 1, len(lines)) if ON_RE.match(lines[j])), None)
        if end is None:  # no matching "on": leave the rest as is
            problem = Problem(
                'no "clang-format on" after this "clang-format off"',
                i + 1,
                len(off[1]),
                hint='add "// clang-format on" after the table',
            )
            skipped.append(skipped_region([problem], lines, tab_width))
            out.extend(lines[i:])
            break
        region = lines[i + 1 : end]
        if not switched_off.isdisjoint(range(i, end + 1)):
            skipped.append(Skipped(i + 1, '"aligny off" in this region'))
            out += lines[i : end + 1]
            i = end + 1
            continue
        base = len(off[1].expandtabs(tab_width))
        nested = next((k for k, line in enumerate(region) if OFF_RE.match(line)), None)
        try:
            if nested is not None:  # a nested "off" is ambiguous
                raise NotConformant(
                    'a second "clang-format off" before "clang-format on"',
                    i + 2 + nested,
                    comment_column(region[nested]),
                    hint='add "// clang-format on" before this line, or remove it',
                )
            aligned, fixes = format_region(region, base, tab_width, i + 2)
        except NotConformant as exc:
            if nested is not None or holds_table(region):
                skipped.append(skipped_region(exc.problems, lines, tab_width))
            elif tables_only:
                skipped.append(Skipped(i + 1, "no table in this region"))
            else:
                try:
                    like = align_like_lines(region, base, tab_width, i + 2)
                except NotConformant as members:  # D56
                    skipped.append(skipped_region(members.problems, lines, tab_width, like_lines=True))
                    like = None
                else:
                    if like is None:
                        skipped.append(Skipped(i + 1, "no table or line group in this region"))  # D46
                if like is not None:
                    region, groups = like
                    tables += [
                        TableInfo(i + 2 + k, start_column(region[k], tab_width), changed, like_lines=True)
                        for k, changed in groups
                    ]
        else:
            first = next(k for k, line in enumerate(region) if not is_blank(line))  # the header
            column = start_column(region[first], tab_width)
            locate(fixes, lines, tab_width)
            tables.append(TableInfo(i + 2 + first, column, aligned != region, fixes))
            region = aligned
        out += [lines[i], *region, lines[end]]
        i = end + 1
    return "".join(out), tables, skipped


def start_column(line: str, tab_width: int) -> int:
    """The 1-based column of a line's first character, tabs counted to the next stop."""
    return len(line[: len(line) - len(line.lstrip())].expandtabs(tab_width)) + 1


def switched_off_lines(lines: list[str]) -> set[int]:
    """The indices of the lines from each "aligny off" to the next "aligny on", or to the
    end of the file (D41)."""
    switched_off = set()
    off = False
    for k, line in enumerate(lines):
        switch = SWITCH_RE.match(split_eol(line)[0])
        if off or (switch and switch[1] == "off"):
            switched_off.add(k)
        if switch:
            off = switch[1] == "off"
    return switched_off


def holds_table(region: list[str]) -> bool:
    """Whether a region left unchanged looks like a table, and so gets detailed errors:
    a line of it starts like a row, with "{" or "[KEY]" (D21, D24, D33). Comments do not
    count, so code with a comment gets only a short info line, and neither does a designated
    value that is not braced, ``[KEY] = 5,``: an array of plain values is no table.
    Lines of a multi-line macro do not count either (``{ \\``)."""
    contents = [split_eol(line)[0] for line in region]
    return any(
        starts_like_row(text.strip()) and not continues(text) and not (k and continues(contents[k - 1]))
        for k, text in enumerate(contents)
    )


def starts_like_row(text: str) -> bool:
    """``{ ...`` or ``[KEY] ...``, but not ``[KEY] = value`` without "{" after "="."""
    if text.startswith("{"):
        return True
    if not text.startswith("[") or text.startswith("[["):  # "[[" starts a C23 attribute
        return False
    designator = ITEM_DESIGNATOR_RE.match(text)  # also "[A][B] =" and "[A].b ="
    if designator is not None:
        return text[designator.end() :].startswith("{")
    end = find_closing(text)
    rest = "" if end is None else text[end + 1 :].lstrip()
    return not rest.startswith("=") or rest[1:].lstrip().startswith("{")


def skipped_region(
    problems: list[Problem], lines: list[str], tab_width: int, like_lines: bool = False
) -> Skipped:
    """The region's problems, located for messages."""
    locate(problems[:MAX_PROBLEMS], lines, tab_width)
    return Skipped(problems[0].line, problems[0].reason, problems, like_lines)


def locate(problems: list[Problem], lines: list[str], tab_width: int) -> None:
    """Add the text of each problem's line, and count its column with tabs expanded, as
    in the editor."""
    for problem in problems:
        text = split_eol(lines[problem.line - 1])[0]
        if problem.column is not None:
            start = len(text[: problem.column].expandtabs(tab_width))
            end = len(text[: problem.column + problem.span].expandtabs(tab_width))
            problem.column, problem.span = start, max(end - start, 1)
        problem.text = text.expandtabs(tab_width)


# --------------------------------------------------------------------------- CLI


def decode(data: bytes) -> str:
    return data.decode(ENCODING, errors="surrogateescape")


def encode(text: str) -> bytes:
    return text.encode(ENCODING, errors="surrogateescape")


class FormatError(Exception):
    """A step failed; the message is shown to the user and nothing is written."""


def is_executable(path: Path) -> bool:
    """True for a program: on Windows a PATHEXT suffix such as .exe, elsewhere the x bit."""
    if os.name == "nt":
        suffixes = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").lower().split(";")
        return path.suffix.lower() in suffixes
    return os.access(path, os.X_OK)


def resolve_executable(name: str) -> str:
    """Find ``--clang-format``: relative to the working directory, else (bare names) on PATH."""
    path = Path(name).resolve()
    if path.is_file():
        if not is_executable(path):
            raise FormatError(
                f"clang-format executable is not a program: {path} "
                "(--clang-format expects the clang-format executable; put FILE after it)"
            )
        return str(path)
    if path.is_dir():
        raise FormatError(f"clang-format executable is a directory: {path}")
    if "/" not in name and "\\" not in name:
        import shutil

        found = shutil.which(name)
        if found is not None:
            return found
        raise FormatError(f"clang-format executable not found: {name} (looked for {path} and on PATH)")
    raise FormatError(f"clang-format executable not found: {path}")


def run_clang_format(executable: str, text: str, filename: str | None) -> str:
    """Return ``text`` formatted by clang-format as if it were the file ``filename``.

    clang-format looks for .clang-format from the directory of ``filename`` upwards, and
    the style may depend on the name (language, main include). Without a name it uses
    the working directory.
    """
    import subprocess

    command = [executable]
    if filename is not None:
        command.append(f"--assume-filename={filename}")
    try:
        result = subprocess.run(command, input=encode(text), capture_output=True, check=False)
    except OSError as exc:
        raise FormatError(f"cannot run {executable}: {exc.strerror or exc}") from exc
    if result.returncode != 0:
        details = decode(result.stderr).strip()
        raise FormatError(f"clang-format exited with code {result.returncode}: {details}")
    if text and not result.stdout:
        raise FormatError("clang-format printed nothing")
    return decode(result.stdout)


def format_text(
    text: str, filename: str | None, clang_format: str | None, tab_width: int, tables_only: bool
) -> tuple[str, list[TableInfo], list[Skipped]]:
    """Optionally run clang-format, then align the tables; also return the tables found
    and the regions left unchanged."""
    if clang_format is not None:
        text = run_clang_format(clang_format, text, filename)
    return align_regions(text, tab_width, tables_only)


@dataclass
class Result:
    """What processing one input found."""

    code: int
    tables: list[TableInfo]
    skipped: list[Skipped]  # regions left unchanged, with the reason


def process(
    text: str,
    filename: str | None,
    clang_format: str | None,
    tab_width: int,
    tables_only: bool,
    dry_run: bool,
) -> tuple[Result, str]:
    """Return the result and the resulting text.

    A dry run keeps the text and fails if any table is not aligned.
    """
    if dry_run:
        _, tables, skipped = align_regions(text, tab_width, tables_only)
        code = EXIT_UNALIGNED if any(t.changed for t in tables) else EXIT_OK
        return Result(code, tables, skipped), text
    formatted, tables, skipped = format_text(text, filename, clang_format, tab_width, tables_only)
    return Result(EXIT_OK, tables, skipped), formatted


def status_text(code: int, tables: list[TableInfo], tables_only: bool, dry_run: bool) -> str:
    """``OK (2 tables, 1 line group found, 1 aligned)`` (D53); ``tables_only`` leaves out the
    line groups, and a dry run, which aligns nothing, the last count."""
    groups = sum(table.like_lines for table in tables)
    found = plural(len(tables) - groups, "table")
    if not tables_only:
        found += f", {plural(groups, 'line group')}"
    found += " found"
    if code != EXIT_OK:
        return f"ERROR ({found})"
    if not tables:
        return f"SKIPPED ({found})"
    if dry_run:
        return f"OK ({found})"
    return f"OK ({found}, {sum(table.changed for table in tables)} aligned)"


def read_file(path: Path) -> str:
    if not path.exists():
        raise FormatError(f"file not found: {path.resolve()}")
    if not path.is_file():
        raise FormatError(f"not a file: {path.resolve()}")
    try:
        return decode(path.read_bytes())
    except OSError as exc:
        raise FormatError(f"cannot read {path.resolve()}: {exc.strerror or exc}") from exc


def process_file(
    path: Path, clang_format: str | None, tab_width: int, tables_only: bool, dry_run: bool
) -> Result:
    """Format ``path`` in place, or with ``dry_run`` only check it."""
    original = read_file(path)
    result, text = process(original, str(path), clang_format, tab_width, tables_only, dry_run)
    if text != original:
        try:
            path.write_bytes(encode(text))
        except OSError as exc:
            raise FormatError(f"cannot write {path.resolve()}: {exc.strerror or exc}") from exc
    return result


def process_stdin(
    filename: str | None, clang_format: str | None, tab_width: int, tables_only: bool, dry_run: bool
) -> Result:
    """Format standard input to standard output, or with ``dry_run`` only check it.

    ``filename`` (--assume-filename) is the name clang-format is told, or None.
    """
    text = decode(sys.stdin.buffer.read())
    result, output = process(text, filename, clang_format, tab_width, tables_only, dry_run)
    if not dry_run:
        sys.stdout.buffer.write(encode(output))
        sys.stdout.flush()
    return result


def report(
    name: str, progress: str, verbosity: int, tables_only: bool, dry_run: bool, step: Callable[[], Result]
) -> int:
    """Run one input, print its progress line and its errors to stderr; return the exit code.

    A table left unchanged is always reported as an error with the reason (D36, D38);
    a dry run then exits with 1, formatting with 0, so an editor still takes the
    formatted text.
    ``progress`` is the ``Formatting [n/N] FILE`` prefix, printed with --verbose
    (``verbosity`` 1); ``-vv`` (2) also notes regions without a table.
    """
    try:
        result = step()
    except FormatError as exc:
        if verbosity:
            print(f"{progress} ... ERROR", file=sys.stderr)
        error(exc)
        return EXIT_ERROR
    code, tables = result.code, result.tables
    unchanged = [region for region in result.skipped if region.problems]
    if dry_run and unchanged:
        code = EXIT_UNALIGNED
    if verbosity:
        print(f"{progress} ... {status_text(code, tables, tables_only, dry_run)}", file=sys.stderr)
    for region in result.skipped if verbosity > 1 else unchanged:
        for line in describe_skipped(name, region):
            print(line, file=sys.stderr)
    if result.code == EXIT_UNALIGNED:
        for table in tables:
            if table.changed:
                what = "lines" if table.like_lines else "table"
                print(f"{name}:{table.line}:{table.column}: error: {what} should be aligned", file=sys.stderr)
                for fix in table.fixes:  # D35
                    print(f"{place(name, fix)}: note: {fix.reason}", file=sys.stderr)
    sys.stderr.flush()
    return code


def place(name: str, problem: Problem) -> str:
    """``FILE:LINE:COL``, or ``FILE:LINE`` for a problem with the whole line."""
    return f"{name}:{problem.line}" + ("" if problem.column is None else f":{problem.column + 1}")


def describe_skipped(name: str, region: Skipped) -> list[str]:
    """The --verbose messages for a region left unchanged, in gcc's levels (D28-D30):
    per problem (at most MAX_PROBLEMS) an error with its place and reason, the line with
    the place marked, and the hint as a note, which belongs to the error before it.
    A region without a table gets one info line (shown with -vv only)."""
    if not region.problems:
        return [f"{name}:{region.line}: info: {region.reason}"]
    what = "line group" if region.like_lines else "table"
    lines = []
    for problem in region.problems[:MAX_PROBLEMS]:
        lines.append(f"{place(name, problem)}: error: {what} left unchanged: {problem.reason}")
        if problem.column is not None:
            lines += excerpt(problem)
        if problem.hint:
            lines.append(f"{place(name, problem)}: note: {problem.hint}")
    rest = region.problems[MAX_PROBLEMS:]
    if rest:
        lines.append(
            f"{name}:{rest[0].line}: note: {plural(len(rest), 'more problem')} in this {what} not shown"
        )
    return lines


def excerpt(problem: Problem) -> list[str]:
    """The problem's line and a marker below it, like clang: "^" at the column and "~"
    under the rest of the span. A long line is cut around the column."""
    text, column = problem.text, problem.column or 0
    start = 0
    if len(text) > EXCERPT_WIDTH:
        start = max(0, min(column - EXCERPT_WIDTH // 3, len(text) - EXCERPT_WIDTH))
    shown = text[start : start + EXCERPT_WIDTH]
    before = "..." if start else ""
    after = "..." if start + EXCERPT_WIDTH < len(text) else ""
    offset = len(before) + column - start
    span = max(1, min(problem.span, len(shown) + len(before) - offset))
    gutter = f"{problem.line:>5} | "
    marker = " " * (len(gutter) - 2) + "| " + " " * offset + "^" + "~" * (span - 1)
    return [(gutter + before + shown + after).rstrip(), marker]


def expand_files(names: list[str]) -> tuple[list[Path], list[str]]:
    """Expand wildcards such as ``src/*.c`` or ``src/**/*.h``; also return patterns without match.

    PowerShell and cmd.exe pass wildcards to programs unexpanded, so aligny expands them
    itself. A name that exists as written is never treated as a pattern.
    """
    files: list[Path] = []
    unmatched: list[str] = []
    seen: set[str] = set()
    for name in names:
        candidates = [name]
        if not GLOB_CHARS.isdisjoint(name) and not Path(name).exists():
            import glob

            # glob.glob, not Path.glob: patterns may be absolute, e.g. C:\src\*.c
            matches = glob.glob(name, recursive=True)  # noqa: PTH207
            candidates = sorted(match for match in matches if Path(match).is_file())
            if not candidates:
                unmatched.append(name)
        for candidate in candidates:
            key = os.path.normcase(Path(candidate).resolve())
            if key not in seen:
                seen.add(key)
                files.append(Path(candidate))
    return files, unmatched


def read_file_list(name: str) -> list[str]:
    """The FILE names in a ``--files`` list: one per line, as clang-format's ``--files``.

    Names are taken as written (relative ones from the working directory); line endings
    are dropped and blank lines skipped. The list is UTF-8, or UTF-16 with a byte order
    mark, as Windows PowerShell's ``>`` writes it.
    """
    path = Path(name)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise FormatError(f"cannot read file list {path.resolve()}: {exc.strerror or exc}") from exc
    try:
        text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError as exc:
        raise FormatError(f"file list {path.resolve()} is not UTF-8 or UTF-16: {exc.reason}") from exc
    return [line.removesuffix("\r") for line in text.split("\n") if line.strip()]


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1: {value}")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aligny",
        description=(
            "Align C initializer tables, and lines that follow one schema, inside "
            "'// clang-format off' / '// clang-format on' regions, optionally after running clang-format. "
            "Each FILE is rewritten in place; with --stdin, read standard input and "
            "write standard output. Nothing changes between '// aligny off' and '// aligny on'."
        ),
        epilog=(
            "Every table left unchanged is reported as "
            '"FILE:LINE:COL: error: table left unchanged: REASON" with the line and a hint '
            "(up to 5 per table); formatting still exits with 0. "
            "exit status: 0 success, 1 --dry-run found unaligned tables or tables left "
            "unchanged, 2 usage, file or clang-format error"
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s version {__version__}")
    parser.add_argument(
        "files",
        nargs="*",
        metavar="FILE",
        help="file to format in place; wildcards such as src/*.c or src/**/*.h are expanded",
    )
    parser.add_argument(
        "--files",
        action="append",
        dest="file_lists",
        metavar="LIST",
        help="also format the files named in LIST, one per line (as clang-format --files); "
        "relative names are taken from the working directory, wildcards are expanded, "
        "blank lines are skipped; may be given more than once",
    )
    parser.add_argument(
        "--stdin",
        action="store_true",
        help="read the source from standard input and write the result to standard output "
        "(for editor integration)",
    )
    parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="change nothing; report each unaligned table as an error at its header "
        "line and exit with 1 if there is any, or any table left unchanged",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help='print "Aligny-formatting N files" first (not with --stdin), then '
        '"Formatting [n/N] FILE ... STATUS" for each FILE, where STATUS is '
        '"OK (x tables, y line groups found, z aligned)" (no aligned count with --dry-run, no '
        'line groups with --tables-only), "SKIPPED (...)" or "ERROR (...)"; give it twice (-vv) to also note '
        '"FILE:LINE: info: no table or line group in this region"',
    )
    parser.add_argument(
        "--tables-only",
        action="store_true",
        help="align only tables, not other regions whose lines all follow one schema "
        "(assignments, #defines, calls of one function, one-line ifs)",
    )
    parser.add_argument(
        "--tab-width",
        type=positive_int,
        default=DEFAULT_TAB_WIDTH,
        metavar="N",
        help=f"spaces per tab stop for the alignment (default: {DEFAULT_TAB_WIDTH})",
    )
    parser.add_argument(
        "--clang-format",
        metavar="EXE",
        help="run this clang-format first; looked up relative to the working directory, "
        "and on PATH if EXE has no directory part; it is told each FILE's name",
    )
    parser.add_argument(
        "--assume-filename",
        metavar="NAME",
        help="with --stdin: the name of the file being formatted; clang-format is told "
        "it (its .clang-format is then found from that file's directory upwards) and "
        "messages use it instead of <stdin>",
    )
    return parser


def error(message: object) -> None:
    print(f"aligny: {message}", file=sys.stderr)


def run(args: argparse.Namespace) -> int:
    try:
        clang_format = resolve_executable(args.clang_format) if args.clang_format else None
    except FormatError as exc:
        error(exc)
        return EXIT_ERROR

    if args.stdin:
        name = args.assume_filename or "<stdin>"
        return report(
            name,
            f"Formatting [1/1] {name}",
            args.verbose,
            args.tables_only,
            args.dry_run,
            lambda: process_stdin(
                args.assume_filename, clang_format, args.tab_width, args.tables_only, args.dry_run
            ),
        )

    names = list(args.files)
    status = EXIT_OK
    for list_name in args.file_lists or []:
        try:
            names += read_file_list(list_name)
        except FormatError as exc:
            error(exc)
            status = EXIT_ERROR
    files, unmatched = expand_files(names)
    for pattern in unmatched:
        error(f"no file matches: {pattern}")
        status = EXIT_ERROR
    if args.verbose and files:
        print(f"Aligny-formatting {plural(len(files), 'file')}", file=sys.stderr)  # D40
    for number, path in enumerate(files, 1):
        code = report(
            str(path),
            f"Formatting [{number}/{len(files)}] {path}",
            args.verbose,
            args.tables_only,
            args.dry_run,
            lambda path=path: process_file(
                path, clang_format, args.tab_width, args.tables_only, args.dry_run
            ),
        )
        status = max(status, code)
    return status


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.dry_run and args.clang_format:
        parser.error(
            "--dry-run checks only the table alignment; drop --clang-format "
            "(use clang-format --dry-run for the rest)"
        )
    if args.stdin and (args.files or args.file_lists):
        parser.error("--stdin reads standard input; do not pass FILE or --files as well")
    if args.assume_filename is not None and not args.stdin:
        parser.error("--assume-filename is for --stdin; clang-format is told each FILE's name anyway")
    if args.assume_filename == "":
        parser.error("--assume-filename needs a file name")
    if not args.stdin and not args.files and not args.file_lists:
        parser.error("no FILE given: pass FILE, --files LIST, or --stdin to read standard input")
    if args.stdin and sys.stdin.isatty():
        parser.error("--stdin, but stdin is a terminal: pipe the source into aligny")
    try:
        return run(args)
    except KeyboardInterrupt:
        error("interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(main())
