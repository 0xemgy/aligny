"""Tests for aligny. Run with: uv run python -m unittest discover -s tests -v"""

import contextlib
import functools
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

import aligny
from aligny import (
    FormatError,
    Problem,
    TableInfo,
    align_regions,
    align_tables,
    as_line_comment,
    describe_skipped,
    excerpt,
    expand_files,
    format_source,
    main,
    resolve_executable,
    row_layout,
    split_braced,
    starts_like_row,
    stop_after,
    tab_stop,
)

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "src" / "aligny.py"
DATA = HERE / "data"
CONFORMANT_INPUT = DATA / "conformant_input.c"
CONFORMANT_EXPECTED = DATA / "conformant_expected.c"
NONCONFORMANT = DATA / "nonconformant.c"
NONCONFORMANT_NOTES = DATA / "nonconformant_notes.txt"  # -vv output for NONCONFORMANT
STYLE_DIR = DATA / "clang_format"  # holds the project .clang-format used by the clang-format test


def find_clang_format() -> str | None:
    """clang-format from $ALIGNY_CLANG_FORMAT, else next to this Python (a venv), else PATH."""
    if configured := os.environ.get("ALIGNY_CLANG_FORMAT"):
        return configured
    search = os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")])
    return shutil.which("clang-format", path=search)


CLANG_FORMAT = find_clang_format()
CLANG_FORMAT_MISSING = "no clang-format: set ALIGNY_CLANG_FORMAT, or install it into the venv"


def needs_clang_format(test: Callable[..., None]) -> Callable[..., None]:
    """Skip a test without clang-format, or fail it if $ALIGNY_REQUIRE_CLANG_FORMAT=1 (as in CI)."""
    if CLANG_FORMAT:
        return test
    if os.environ.get("ALIGNY_REQUIRE_CLANG_FORMAT") == "1":

        @functools.wraps(test)
        def fail(self: unittest.TestCase) -> None:
            self.fail(f"{CLANG_FORMAT_MISSING}; required because ALIGNY_REQUIRE_CLANG_FORMAT=1")

        return fail
    return unittest.skip(CLANG_FORMAT_MISSING)(test)


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


class TestDataFiles(unittest.TestCase):
    def test_conformant_tables_match_expected_file(self) -> None:
        self.assertEqual(format_source(read(CONFORMANT_INPUT)), read(CONFORMANT_EXPECTED))

    def test_expected_file_is_stable(self) -> None:
        expected = read(CONFORMANT_EXPECTED)
        self.assertEqual(format_source(expected), expected)

    def test_nonconformant_tables_are_unchanged(self) -> None:
        source = read(NONCONFORMANT)
        self.assertEqual(format_source(source), source)


class ReasonTests(unittest.TestCase):
    """Why a region is left unchanged: one note per region, at the line it is about."""

    def skipped(self, source: str) -> list[tuple[int, str]]:
        return [(region.line, region.reason) for region in align_regions(source)[2]]

    def test_every_nonconformant_region_gets_one_reason(self) -> None:
        source = read(NONCONFORMANT)
        lines = source.splitlines()
        markers = [k for k, line in enumerate(lines, 1) if re.match(r"\s*// clang-format off", line)]
        skipped = self.skipped(source)
        # one region holds a nested "off", which belongs to it, and one is switched off (D41)
        self.assertEqual(len(skipped), len(markers) - 2)
        self.assertTrue(all(reason for _, reason in skipped))
        for line, _ in skipped:  # each note points into its own region or at its marker
            self.assertTrue(any(marker <= line for marker in markers))

    def test_conformant_tables_get_no_reason(self) -> None:
        self.assertEqual(self.skipped(read(CONFORMANT_INPUT)), [])

    def test_reason_points_at_the_line(self) -> None:
        cases = {
            "// a, b\n{ 1, 2 },\nint x;\n": (
                4,
                'neither a row "{ ... }," nor a header comment "// label, ..."',
            ),
            "// a, b\n{ 1, 2 } x\n": (3, 'the row does not end with "},"'),
            "// a, b\n{ 1, 2 },\n{ 1 },\n": (4, "this row has 1 value, the first row (line 3) has 2"),
            "// a, b\n{ 1, 2 },\n{ 1, { 2 } },\n": (
                4,
                "column 2 has a list of 1 item here, but a plain value in the first row (line 3)",
            ),
            "// k, a\n[K = { 1 },\n": (3, 'the "[" of the key is not closed'),
            "// k, a\n[K] { 1 },\n": (3, 'the key is not followed by "="'),
            "// a\n// b\n": (1, "no table or line group in this region"),
            '// n, .c.d x, p\n{ "a", .c.d = { 3 }, 1 },\n// n, .c.e, p\n{ "b", .c.e = { 1 }, 2 },\n': (
                4,
                'label 2 has no label for the first item after ".c.e"',
            ),
            "": (1, "no table or line group in this region"),
            "\n \n": (1, "no table or line group in this region"),
            "int x;\n": (1, "no table or line group in this region"),
            "// a\n": (1, "no table or line group in this region"),
            "{ 1 },\n": (2, "a table needs a header line and at least one row"),
        }
        for body, expected in cases.items():
            with self.subTest(body=body):
                source = f"// clang-format off\n{body}// clang-format on\n"
                self.assertEqual(self.skipped(source), [expected])

    def test_union_header_line_with_too_many_labels(self) -> None:
        source = (
            "// clang-format off\n"
            "// name, .cfg.digital pin, prio\n"
            '{ "door", .cfg.digital = { 3 }, 1 },\n'
            "// name, .cfg.analog channel, scale, extra, prio\n"
            '{ "temp", .cfg.analog = { 0, 1 }, 2 },\n'
            "// clang-format on\n"
        )
        self.assertEqual(
            self.skipped(source),
            [
                (
                    4,
                    "this header line has 3 labels for the items of .cfg.analog, its rows have 2 (as on line 5)",
                )
            ],
        )

    def test_union_reason_needs_a_header_that_names_the_union(self) -> None:
        # ".x.y = 1" without a union label is a plain value: the header count is the reason
        plain = "// clang-format off\n// a, b, c\n{ .x.y = 1, 2 },\n// clang-format on\n"
        self.assertEqual(self.skipped(plain), [(2, "the header has 3 labels, the rows need 2")])
        union = "// clang-format off\n// .x.y a, b, c\n{ .x.y = 1, 2 },\n// clang-format on\n"
        self.assertEqual(self.skipped(union)[0][0], 3)
        self.assertIn("not a supported union member", self.skipped(union)[0][1])

    def test_notes_for_every_nonconformant_case(self) -> None:
        # Regenerate after an intended change and review the diff case by case (AGENTS.md).
        command = [sys.executable, str(SCRIPT), "-n", "-vv", NONCONFORMANT.name]
        result = subprocess.run(command, cwd=DATA, capture_output=True)
        self.assertEqual(result.returncode, 1)  # tables left unchanged are errors (D31)
        notes = result.stderr.decode().replace("\r\n", "\n")
        self.assertEqual(notes, read(NONCONFORMANT_NOTES).replace("\r\n", "\n"))

    def test_every_row_with_a_problem_is_noted_up_to_five(self) -> None:
        rows = "".join(f"{{ {k} }},\n" for k in range(7))
        source = f"// clang-format off\n// a, b\n{{ 1, 2 }},\n{rows}// clang-format on\n"
        [region] = align_regions(source)[2]
        self.assertEqual([problem.line for problem in region.problems], list(range(4, 11)))
        notes = describe_skipped("t.c", region)
        self.assertEqual(sum(": error: table left unchanged:" in note for note in notes), 5)
        self.assertEqual(notes[-1], "t.c:9: note: 2 more problems in this table not shown")

    def test_columns_count_tabs_like_the_editor(self) -> None:
        source = "// clang-format off\n// a, b\n{ 1, 2 },\n\t{ 3 },\n// clang-format on\n"
        [problem] = align_regions(source, tab_width=4)[2][0].problems
        self.assertEqual((problem.line, problem.column, problem.text), (4, 8, "    { 3 },"))
        self.assertEqual(excerpt(problem), ["    4 |     { 3 },", "      |         ^"])

    def test_long_lines_are_cut_around_the_column(self) -> None:
        problem = Problem("r", 7, column=250, span=3, text="x" * 300)
        self.assertEqual(excerpt(problem), ["    7 | ..." + "x" * 100, "      | " + " " * 53 + "^~~"])
        problem = Problem("r", 7, column=10, span=200, text="y" * 300)
        self.assertEqual(
            excerpt(problem), ["    7 | " + "y" * 100 + "...", "      | " + " " * 10 + "^" + "~" * 89]
        )

    def test_values_are_located_past_literals_and_comments(self) -> None:
        line = '  [K] = { "a,b", /* c, } */ x, f(1, 2) },'
        starts = [start for start, _ in row_layout(line)[0]]
        self.assertEqual([line[start : start + 3] for start in starts], ['"a,', "/* ", "f(1"])
        self.assertEqual(line[row_layout(line)[1]], "}")

    def test_regions_without_a_table_get_a_short_info_line(self) -> None:
        # D24: a comment does not make a region look like a table, a line starting like a row does
        source = "x;\n// clang-format off\n// keep the order\nint f(void);\n// clang-format on\n"
        [region] = align_regions(source)[2]
        self.assertEqual(
            describe_skipped("t.c", region), ["t.c:2: info: no table or line group in this region"]
        )
        # an array of plain designated values is no table, but a table may hold a bad row
        plain = "// clang-format off\n// a\n[0] = 1,\n[1] = 2\n[2] = 3,\n// clang-format on\n"
        self.assertEqual(self.skipped(plain), [(1, "no table or line group in this region")])
        table = "// clang-format off\n// a\n[0] = { 1 },\n[1] = 2,\n// clang-format on\n"
        self.assertEqual(self.skipped(table), [(4, 'the key is not followed by "= {"')])

    def test_lines_that_start_like_a_row(self) -> None:
        for text in (
            "{ 1 },",
            "{",
            "[K] = { 1 },",
            "[K]={1},",
            "[K] { 1 },",
            "[K = { 1 },",
            "[A[1]] = {",
            "[A][B] = { 1 },",
        ):
            with self.subTest(text=text):
                self.assertTrue(starts_like_row(text))
        for text in (
            "[K] = 1,",
            "[A[1]] = x,",
            "[K] =",
            "[A][B] = 1,",
            "[A].b = 1,",
            "// { 1 },",
            "x = { 1 },",
        ):
            with self.subTest(text=text):
                self.assertFalse(starts_like_row(text))

    def test_markers_without_a_region(self) -> None:
        self.assertEqual(
            self.skipped("int x;\n// clang-format off\nint y;\n"),
            [(2, 'no "clang-format on" after this "clang-format off"')],
        )
        self.assertEqual(
            self.skipped("// clang-format off\n// clang-format off\n// clang-format on\n"),
            [(2, 'a second "clang-format off" before "clang-format on"')],
        )


class ScannerTests(unittest.TestCase):
    def test_splits_on_top_level_commas_and_stops_at_the_closer(self) -> None:
        group = "{ a, f(b, c), { d, e } }"
        self.assertEqual(split_braced(group + ", // x"), (len(group) - 1, ["a", "f(b, c)", "{ d, e }"]))
        self.assertEqual(split_braced("[KEY] = {"), (4, ["KEY"]))

    def test_skips_literals_and_block_comments(self) -> None:
        text = r"""{ "a,}", '\'', ',', "\"{", /* , } */ x }"""
        self.assertEqual(
            split_braced(text), (len(text) - 1, ['"a,}"', r"'\''", "','", r'"\"{"', "/* , } */ x"])
        )

    def test_rejects_what_is_not_one_balanced_group(self) -> None:
        for text in ["", "a, b", "{ a ]", "{ (a }", "{ a", "{ a // }", '{ "a }', "{ 'a }", "{ /* a }"]:
            with self.subTest(text=text):
                self.assertIsNone(split_braced(text))


class LayoutTests(unittest.TestCase):
    def test_tab_stop_keeps_columns_already_on_a_stop(self) -> None:
        self.assertEqual([tab_stop(n) for n in (0, 1, 4, 5, 8)], [0, 4, 4, 8, 8])

    def test_stop_after_skips_the_stop_text_ends_on(self) -> None:
        self.assertEqual([stop_after(n) for n in (0, 1, 3, 4, 5, 8)], [4, 4, 4, 8, 8, 12])
        self.assertEqual([stop_after(n, 8) for n in (7, 8)], [8, 16])

    def test_requested_example(self) -> None:
        source = (
            "  // clang-format off\n"
            "  //name        , cycle     , interrupt\n"
            '{   "10us"      , 10000     , ISR_10US        },\n'
            '{   "100usa"    , 100000    , ISR_100US       },\n'
            "  // clang-format on\n"
        )
        # Base 2: the first value goes on stop 8, the first one that leaves room for "// ".
        # '"100usa"' and "100000" end on stops 16 and 28, so their commas skip to 20 and 32.
        expected = (
            "  // clang-format off\n"
            "  //    name        , cycle     , interrupt\n"
            '  {     "10us"      , 10000     , ISR_10US  },\n'
            '  {     "100usa"    , 100000    , ISR_100US },\n'
            "  // clang-format on\n"
        )
        self.assertEqual(format_source(source), expected)

    def test_tab_width_8(self) -> None:
        expected = (
            "// clang-format off\n//      a       , b\n{       1       , 2     },\n// clang-format on\n"
        )
        self.assertEqual(format_source(TABLE, tab_width=8), expected)

    def test_value_ending_on_a_stop_skips_to_the_next_stop(self) -> None:
        # "abcd" starts at 4 and ends on stop 8, so its comma skips to stop 12;
        # "wxyz12" starts at 14 and ends on stop 20, so "}" skips to stop 24.
        source = "// clang-format off\n// a, b\n{abcd, wxyz12},\n// clang-format on\n"
        expected = "// clang-format off\n//  a       , b\n{   abcd    , wxyz12    },\n// clang-format on\n"
        self.assertEqual(format_source(source), expected)

    def test_nested_list_items_are_aligned(self) -> None:
        source = "// clang-format off\n// a, list\n{ 1, {3,4} },\n{ 2, { 15 ,6 } },\n// clang-format on\n"
        expected = (
            "// clang-format off\n//  a   , list\n"
            "{   1   , { 3,  4 } },\n{   2   , { 15, 6 } },\n// clang-format on\n"
        )
        self.assertEqual(format_source(source), expected)

    def test_trailing_line_comments_are_aligned(self) -> None:
        source = "// clang-format off\n// a\n{ 1 },// one\n{ 22 },\n[X] = {3},\n// clang-format on\n"
        self.assertEqual(format_source(source), source)  # mixed row kinds stay unchanged
        source = "// clang-format off\n// a\n{ 1 },// one\n{ 22 },\n{ 333 },   // three\n// clang-format on\n"
        expected = (
            "// clang-format off\n//  a\n"
            "{   1   },  // one\n{   22  },\n{   333 },  // three\n// clang-format on\n"
        )
        self.assertEqual(format_source(source), expected)

    def test_equals_skips_the_stop_a_designator_ends_on(self) -> None:
        # "[ABCDEF]" ends on stop 8, so "=" skips to stop 12; "[A]" is padded to it.
        source = "// clang-format off\n// v\n[ABCDEF]={1},\n[A]={2},\n// clang-format on\n"
        expected = (
            "// clang-format off\n//              v\n"
            "[ABCDEF]    = { 1   },\n[A]         = { 2   },\n// clang-format on\n"
        )
        self.assertEqual(format_source(source), expected)

    def test_header_may_label_each_list_item(self) -> None:
        # The list is laid out like a row: items on tab stops, labels above them.
        source = "// clang-format off\n// a, x, y\n{ 1, { 2, 3 } },\n// clang-format on\n"
        expected = (
            "// clang-format off\n//  a   ,   x   , y\n{   1   , { 2   , 3 }   },\n// clang-format on\n"
        )
        self.assertEqual(format_source(source), expected)

    def test_per_item_equals_signs_skip_the_stop_a_designator_ends_on(self) -> None:
        # ".p" and ".q.rst" end on stops 12 and 32, so "=" skips to 16 and 36; ".q.r" is
        # padded. The first label ".p x" puts ".p" above the designator and "x" above the item.
        source = (
            "// clang-format off\n// a, .p x, y, z\n"
            "{ 1, .p = { 2, .q.r = 3 }, {.m=4} },\n{ 1, .p = { 2, .q.rst = 3 }, {.m=4} },\n"
            "// clang-format on\n"
        )
        expected = (
            "// clang-format off\n//  a   , .p        x   , y                 ,   z\n"
            "{   1   , .p    = { 2   , .q.r      = 3 }   , { .m  = 4 }   },\n"
            "{   1   , .p    = { 2   , .q.rst    = 3 }   , { .m  = 4 }   },\n"
            "// clang-format on\n"
        )
        self.assertEqual(format_source(source), expected)

    def test_designated_rows_take_no_key_label(self) -> None:
        # The [KEY] column takes no label (D39), so three labels for two columns are one
        # per item: "k" above 1 (column 8), "a" above 2 (16), "list" above 3 (22).
        source = "// clang-format off\n// k, a, list\n[K] = { 1, { 2, 3 } },\n// clang-format on\n"
        expected = (
            "// clang-format off\n//      k   ,   a   , list\n"
            "[K] = { 1   , { 2   , 3     }   },\n// clang-format on\n"
        )
        self.assertEqual(format_source(source), expected)

    def test_a_label_for_the_key_is_reported(self) -> None:
        source = "// clang-format off\n// key, a, b\n[K] = { 1, 2 },\n// clang-format on\n"
        self.assertEqual(format_source(source), source)
        problem = align_regions(source)[2][0].problems[0]
        self.assertEqual(problem.reason, 'label 1 ("key") labels the [KEY] column, which takes no label')
        self.assertEqual((problem.line, problem.column, problem.span), (2, 3, 3))
        self.assertEqual(problem.hint, 'remove "key" and its comma')

    def test_designated_cells_keep_their_designator(self) -> None:
        source = "// clang-format off\n// a, list\n{ .a=1, .list ={2,3} },\n// clang-format on\n"
        expected = "// clang-format off\n//  a       , list\n{   .a = 1  , .list = { 2, 3 }  },\n// clang-format on\n"
        self.assertEqual(format_source(source), expected)

    def test_designated_rows_never_get_extra_equals(self) -> None:
        source = "// clang-format off\n// v\n[A]={1},\n// clang-format on\n"
        expected = "// clang-format off\n//      v\n[A] = { 1   },\n// clang-format on\n"
        self.assertEqual(format_source(source), expected)


class CellTests(unittest.TestCase):
    def test_a_nested_member_needs_a_plain_value(self) -> None:
        for value in ("{ .m = }", "{ .m = .n = 1 }"):
            with self.subTest(value=value):
                self.assertIsNone(aligny.parse_value(value))


class UnionTests(unittest.TestCase):
    SOURCE = (
        "// clang-format off\n"
        "// name, .u.a x, y, n\n"
        '{ "p", .u.a = { 1, 2 }, 7 },\n'
        "// name, .u.long_type first_item, n\n"
        '{ "q", .u.long_type = { 3 }, 8 },\n'
        "// name, .u.a x, y, n\n"
        '{ "r", .u.a = { 44, 5 }, 9 },\n'
        "// clang-format on\n"
    )

    def test_only_rows_that_are_no_union_member_are_reported(self) -> None:
        source = "// clang-format off\n// .cfg.a x, y\n{ .cfg.a = { 1, 2 } },\n{ .cfg.b = 3 },\n// clang-format on\n"
        problems = align_regions(source)[2][0].problems
        self.assertEqual([problem.line for problem in problems], [4])
        self.assertIn("is not a supported union member", problems[0].reason)

    def test_closing_braces_and_following_columns_line_up_for_every_type(self) -> None:
        lines = format_source(self.SOURCE).splitlines()
        rows = [line for line in lines if line.startswith("{")]
        self.assertEqual(len({row.index("}") for row in rows}), 1)
        self.assertEqual(len({row.rindex(",", 0, -1) for row in rows}), 1)  # comma before n
        headers = [line for line in lines[1:-1] if line.startswith("//")]
        self.assertEqual(len({header.rindex(",") for header in headers}), 1)
        self.assertEqual(rows[0].rindex(",", 0, -1), headers[0].rindex(","))

    def test_items_line_up_with_their_type_header(self) -> None:
        lines = format_source(self.SOURCE).splitlines()
        self.assertEqual(lines[1].index("x"), lines[2].index("1"))
        self.assertEqual(lines[1].index(", y"), lines[2].index(", 2"))
        self.assertEqual(lines[3].index("first_item"), lines[4].index("3"))
        self.assertEqual(lines[1], lines[5])  # a repeated header comes out the same

    def test_result_is_stable(self) -> None:
        formatted = format_source(self.SOURCE)
        self.assertNotEqual(formatted, self.SOURCE)
        self.assertEqual(format_source(formatted), formatted)


class RegionTests(unittest.TestCase):
    def test_only_lines_between_markers_change(self) -> None:
        source = "int a[] = {1,2,  3};\n// clang-format off\n// a\n{1},\n// clang-format on\n{ 2 },\n"
        expected = (
            "int a[] = {1,2,  3};\n// clang-format off\n//  a\n{   1   },\n// clang-format on\n{ 2 },\n"
        )
        self.assertEqual(format_source(source), expected)

    def test_off_without_on_leaves_the_rest_of_the_file_unchanged(self) -> None:
        # The complete region above is still aligned; from the unmatched "off" on, nothing changes.
        complete = "// clang-format off\n// a\n{1},\n// clang-format on\n"
        unmatched = "// clang-format off\n// a\n{1},\nint x  =1;\n// a\n{2},\n"
        expected = "// clang-format off\n//  a\n{   1   },\n// clang-format on\n"
        self.assertEqual(format_source(complete + unmatched), expected + unmatched)

    def test_blank_lines_between_rows_are_kept_and_emptied(self) -> None:
        source = "// clang-format off\n// a\n{1},\n  \t\r\n\n{22},\n// clang-format on\n"
        expected = "// clang-format off\n//  a\n{   1   },\n\r\n\n{   22  },\n// clang-format on\n"
        self.assertEqual(format_source(source), expected)  # each blank line keeps its line ending

    def test_blank_lines_at_the_edges_are_removed(self) -> None:
        # D34: before the first row and after the last one; the table counts from its header
        expected = "// clang-format off\n//  a\n{   1   },\n{   2   },\n// clang-format on\n"
        cases = {
            ("", "// a", "{1},", "{2},"): (
                3,
                [(2, None, "formatting removes this blank line before the first row")],
            ),
            ("// a", "", "{1},", "{2},"): (
                2,
                [(3, None, "formatting removes this blank line before the first row")],
            ),
            ("// a", "{1},", "{2},", " ", "\t"): (
                2,
                [
                    (5, None, 'formatting removes this blank line before "clang-format on"'),
                    (6, None, 'formatting removes this blank line before "clang-format on"'),
                ],
            ),
        }
        for lines, (header, fixes) in cases.items():
            with self.subTest(lines=lines):
                source = "\n".join(["// clang-format off", *lines, "// clang-format on", ""])
                text, [table], skipped = align_regions(source)
                self.assertEqual((text, skipped), (expected, []))
                self.assertEqual(table.line, header)
                self.assertEqual([(fix.line, fix.column, fix.reason) for fix in table.fixes], fixes)

    def test_mechanical_fixes_in_rows_and_headers(self) -> None:
        # D34: the layout writes these as if they were right, and notes each fix (D35)
        source = (
            "// clang-format off\n"
            "\t// a, b,\n"
            "{ 1, 2, }, /* c */\n"
            "{ 3, 4 } // d\n"
            "{ 5, 6 }\n"
            "// clang-format on\n"
        )
        expected = (
            "// clang-format off\n"
            "//  a   , b\n"
            "{   1   , 2 },  // c\n"
            "{   3   , 4 },  // d\n"
            "{   5   , 6 },\n"
            "// clang-format on\n"
        )
        text, [table], _ = align_regions(source)
        self.assertEqual(text, expected)
        self.assertEqual(
            [(fix.line, fix.column, fix.reason) for fix in table.fixes],
            [
                (2, 11, 'formatting removes the "," at the end of the header'),  # tab counted as 4
                (3, 6, 'formatting removes the "," before "}"'),
                (3, 11, 'formatting writes the comment as "// c"'),
                (4, 7, 'formatting adds "," after "}"'),
                (5, 7, 'formatting adds "," after "}"'),
            ],
        )
        self.assertEqual(format_source(text), text)

    def test_what_is_not_fixed(self) -> None:
        # D34: only what has one clear fix; Doxygen comments, ",," and code stay errors
        for row, header in (
            ("{ 1, 2 }, /** c */", "// a, b"),
            ("{ 1, 2 }, /*! c */", "// a, b"),
            ("{ 1, 2 }, /* c */ /* d */", "// a, b"),
            ("{ 1, 2 } x", "// a, b"),
            ("{ 1, 2, , },", "// a, b"),
            ("{ , },", "// a, b"),
            ("{ 1, 2 },", "// a,, b"),
            ("{ 1, 2 },", "// a, b,,"),
        ):
            with self.subTest(row=row, header=header):
                source = f"// clang-format off\n{header}\n{row}\n// clang-format on\n"
                self.assertEqual(align_tables(source), (source, []))

    def test_line_comments_from_block_comments(self) -> None:
        cases = {"/* c */": "// c", "/*c*/": "// c", "/* */": "//", "/* a // b */": "// a // b"}
        for block, line in cases.items():
            with self.subTest(block=block):
                self.assertEqual(as_line_comment(block), line)
        for text in ("/**/", "/** c */", "/*! c */", "/* a */ b", "/* a */ /* b */", "// c", "/* c"):
            with self.subTest(text=text):
                self.assertIsNone(as_line_comment(text))


def region(*lines: str, indent: str = "") -> str:
    return "".join(
        f"{line}\n" for line in [f"{indent}// clang-format off", *lines, f"{indent}// clang-format on"]
    )


class LikeLineTests(unittest.TestCase):
    """Regions without a table whose lines follow one schema (D42-D49). The layouts are in
    conformant_expected.c, case 14."""

    def test_lines_are_indented_like_the_marker_but_defines_start_in_the_first_column(self) -> None:
        self.assertEqual(
            format_source(region("a = 1;", "\t// b", " ", "\tbbbb = 2;", indent="  ")),
            region("  a     = 1;", "  // b", "", "  bbbb  = 2;", indent="  "),
        )
        self.assertEqual(
            format_source(region("\t#define  A  1", "\t// b", "  #  define BBB(x)\tx", indent="  ")),
            region("#define A           1", "// b", "#  define BBB(x)    x", indent="  "),
        )

    def test_line_endings_and_tab_width(self) -> None:
        source = "// clang-format off\r\na = 1;\r\nbb = 2;\n// clang-format on"
        expected = "// clang-format off\r\na       = 1;\r\nbb      = 2;\n// clang-format on"
        self.assertEqual(format_source(source, tab_width=8), expected)

    def test_tables_info_points_at_the_first_line_of_code(self) -> None:
        source = region("// c", "\ta = 1;", "\tbb = 2;", indent="\t")
        self.assertEqual(
            align_tables(source)[1], [TableInfo(line=3, column=5, changed=True, like_lines=True)]
        )
        self.assertEqual(
            align_tables(format_source(source))[1],
            [TableInfo(line=3, column=5, changed=False, like_lines=True)],
        )

    def test_lines_that_line_up(self) -> None:
        cases = {
            ("x->a  = 1;", "y[2] <<= f(a, b);"): ("x->a    = 1;", "y[2]    <<= f(a, b);"),
            (".a = b ? c : d,", ".bcd = '\"'"): (".a      = b ? c : d,", ".bcd    = '\"'"),
            ("a = b == c; /* d */ ", 'b = "//"; // e'): ("a   = b == c;   /* d */", 'b   = "//";     // e'),
            ("std::x = /* ; */ 1;", "y = 2;"): ("std::x  = /* ; */ 1;", "y       = 2;"),
            ("(void)f (a, b);", "(void) f(cc, d);"): ("(void)f (a  , b );", "(void) f(cc , d );"),
            ("p->f(a, b),", "p->f(c, d)"): ("p->f(a  , b ),", "p->f(c  , d )"),
            ("if(a){}", "if (b) { c(); } /* d */"): ("if(a)   {       }", "if (b)  { c();  }   /* d */"),
        }
        for lines, expected in cases.items():
            with self.subTest(lines=lines):
                self.assertEqual(format_source(region(*lines)), region(*expected))
                self.assertEqual(format_source(region(*expected)), region(*expected))

    def test_what_is_left_unchanged(self) -> None:
        cases = [
            ("x  = 1;",),  # one line (D48)
            ("x  = 1;", "f(a,  b);"),  # different schemas
            ("f(a,  b);", "g(a,  b);"),  # different functions
            ("f(a,  b);", "f(a,  b,  c);"),  # different numbers of arguments
            ("f(a );", "f(bb );"),  # one argument
            ("f(a, );", "f(b, );"),  # an empty argument
            ("f(a,  b) + 1;", "f(a,  b) + 1;"),
            ("return (a,  b);", "return (c,  d);"),
            ("x  = 1;", "y  = 2,"),  # different ends
            ("x  = 1", "y  = 2"),  # no end
            ("x  = 1,", "y  = 2", "z  = 3,"),
            ("x  = 1; y  = 2;", "x  = 1; y  = 2;"),  # two statements
            ("int x  = 1, y;", "int z  = 1, y;"),
            ("x  = ;", "y  = ;"),
            ("= 1;", "= 2;"),
            ("case A: x  = 1;", "case B: x  = 2;"),  # D43
            ("if (a) x  = 1;", "if (b) x  = 2;"),
            ("if (a)  { b(); } else { c(); }", "if (a)  { b(); } else { c(); }"),
            ("if (a)  b = { c }", "if (b)  b = { c }"),
            ("if (a)  { b(); } c", "if (a)  { b(); } c"),
            ("if (a)  { b(); };", "if (a)  { b(); };"),
            ("x  = (1;", "y  = 2);"),  # brackets
            ("x  = (1];", "y  = 2;"),
            ('x  = "1;', "y  = 2;"),  # an open literal or comment
            ("x  = 1; /* a", "y  = 2; */"),
            ("x  = 1; // a \\", "y  = 2;"),  # continued lines that are no macro
            ("#define A  1 \\",),  # a macro that does not end in the region
            ("#define A", "#define B  1"),
            ("#include  <a>", "#include  <b>"),
            ("a  + b;", "c  + d;"),
            (";", ";"),
            ("1,  0,", "0,  1,"),
            ("int  (*f)(void); /**< a */", "int  (*g)(void); /**< b */"),  # not members (D57)
            ("int  (*a)[2]; /**< a */", "int  (*b)[2]; /**< b */"),
            ("int  a, b; /**< a */", "int  c, d; /**< b */"),
            ("int  : 3; /**< a */", "int  : 0; /**< b */"),
            ("int  a __attribute__((packed)); /**< a */", "int  b; /**< b */"),
            ("int  a : ; /**< a */", "int  b; /**< b */"),
            ("int  a[2] b; /**< a */", "int  b; /**< b */"),
            ("(void)  a; /**< a */", "int  b; /**< b */"),
            ("a  + b; /**< a */", "int  b; /**< b */"),
            ("a.b  c; /**< a */", "int  b; /**< b */"),
            ("a  ? b; /**< a */", "int  b; /**< b */"),
            ("return  a; /**< a */", "return  b; /**< b */"),
            ("x  y;", "z  = 1;"),  # a member among other lines: no error (D56)
            ("int  a;",),  # a single member: no group, no error (D48, D65)
        ]
        for lines in cases:
            with self.subTest(lines=lines):
                text, tables, skipped = align_regions(region(*lines))
                self.assertEqual((text, tables), (region(*lines), []))
                self.assertEqual(
                    [note.reason for note in skipped], ["no table or line group in this region"]
                )  # D46
                self.assertEqual(skipped[0].problems, [])

    def test_tables_only_turns_it_off(self) -> None:
        lines, table = region("a = 1;", "bb = 2;"), region("// a", "{1},")
        aligned_lines, aligned_table = region("a   = 1;", "bb  = 2;"), region("//  a", "{   1   },")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.c"
            for options, expected in {
                (): aligned_lines + aligned_table,
                ("--tables-only",): lines + aligned_table,
            }.items():
                with self.subTest(options=options):
                    path.write_bytes((lines + table).encode())
                    with contextlib.redirect_stderr(io.StringIO()) as stderr:
                        self.assertEqual(main([*options, "--dry-run", str(path)]), 1)
                        self.assertEqual(main([*options, str(path)]), 0)
                        self.assertEqual(main([*options, "--dry-run", str(path)]), 0)
                    self.assertEqual(read(path), expected)
                    self.assertEqual(stderr.getvalue().count("table should be aligned"), 1)
                    self.assertEqual(stderr.getvalue().count("lines should be aligned"), 0 if options else 1)

    def test_messages_tell_line_groups_from_tables(self) -> None:
        # D53; with --tables-only the messages are about tables only
        source = region("a = 1;", "bb = 2;") + region("// a", "{1},") + region("f();")
        start = "Aligny-formatting 1 file\nFormatting [1/1] a.c ... "
        table = "a.c:6:1: error: table should be aligned\n"
        cases = {
            ("-vv", "-n"): "ERROR (1 table, 1 line group found)\n"
            "a.c:9: info: no table or line group in this region\n"
            f"a.c:2:1: error: lines should be aligned\n{table}",
            ("-vv", "-n", "--tables-only"): "ERROR (1 table found)\n"
            "a.c:1: info: no table in this region\n"
            f"a.c:9: info: no table in this region\n{table}",
            ("-v", "--tables-only"): "OK (1 table found, 1 aligned)\n",
            ("-v",): "OK (1 table, 1 line group found, 1 aligned)\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.c"
            path.write_bytes(source.encode())
            for options, expected in cases.items():
                with self.subTest(options=options), contextlib.redirect_stderr(io.StringIO()) as stderr:
                    main([*options, str(path)])
                    self.assertEqual(stderr.getvalue().replace(str(path), "a.c"), start + expected)

    def test_nothing_changes_outside_of_regions(self) -> None:
        source = "a = 1;\nbbbbbb = 2;\n"
        self.assertEqual(format_source(source), source)


class MemberTests(unittest.TestCase):
    """Struct members (D54-D59, D64)."""

    def test_members_line_up(self) -> None:
        cases = {
            ("uint32_t  x; /**< a */", "const foo_t * p; /**< b */"): (
                "uint32_t        x;  /**< a */",
                "const foo_t    *p;  /**< b */",
            ),
            # "*const" before the name stays with the type, "*"s hang (D55, D59)
            ("int *const p; /**< a */", "char * * pp; /**< b */", "const char *const *n; /**< c */"): (
                "int *const          p;  /**< a */",
                "char              **pp; /**< b */",
                "const char *const  *n;  /**< c */",
            ),
            # arrays and bitfields (D57)
            ("uint8_t buf[4][N]; /**< a */", "uint32_t mode:3; /**< b */", "uint8_t data[]; /**< c */"): (
                "uint8_t     buf[4][N];          /**< a */",
                "uint32_t    mode        : 3;    /**< b */",
                "uint8_t     data[];             /**< c */",
            ),
            (
                "[[deprecated]] int a; /**< a */",
                "PACKED(4) _Atomic(int) b; /**< b */",
                "_Alignas(8) struct s c; /**< c */",
                "typeof(x) *d; /**< d */",
            ): (
                "[[deprecated]] int      a;  /**< a */",
                "PACKED(4) _Atomic(int)  b;  /**< b */",
                "_Alignas(8) struct s    c;  /**< c */",
                "typeof(x)              *d;  /**< d */",
            ),
        }
        for lines, expected in cases.items():
            with self.subTest(lines=lines):
                self.assertEqual(format_source(region(*lines)), region(*expected))
                self.assertEqual(format_source(region(*expected)), region(*expected))

    def test_every_member_needs_a_doxygen_comment(self) -> None:
        # D56, D64: the region is left unchanged with an error per member
        lines = ("int  a; /**< a */", "int  b;", "int  c; ///< c", "int  d; // d", "int  e; /* e */")
        text, tables, skipped = align_regions(region(*lines, indent="    "))
        self.assertEqual((text, tables), (region(*lines, indent="    "), []))
        self.assertEqual(
            [(p.line, p.column, p.span, p.reason, p.hint) for p in skipped[0].problems],
            [
                (3, 6, 1, "member without a /**< ... */ comment", 'add "/**< ... */" after ";"'),
                (4, 8, 6, "member comment is not /**< ... */", 'write "/**< ... */"'),
                (5, 8, 4, "member comment is not /**< ... */", 'write "/**< ... */"'),
                (6, 8, 7, "member comment is not /**< ... */", 'write "/**< ... */"'),
            ],
        )
        self.assertEqual(
            describe_skipped("a.c", skipped[0])[:4],
            [
                "a.c:3:7: error: line group left unchanged: member without a /**< ... */ comment",
                "    3 | int  b;",
                "      |       ^",
                'a.c:3:7: note: add "/**< ... */" after ";"',
            ],
        )

    def test_messages_and_exit_codes(self) -> None:
        many = [f"int  m{k};" for k in range(7)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.c"
            path.write_bytes(region(*many).encode())
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(main(["-n", str(path)]), 1)
                self.assertEqual(main([str(path)]), 0)
                self.assertEqual(main(["--tables-only", "-n", str(path)]), 0)
            output = stderr.getvalue().replace(str(path), "a.c")
            self.assertEqual(output.count("error: line group left unchanged"), 10)
            self.assertIn("a.c:7: note: 2 more problems in this line group not shown", output)
            self.assertEqual(read(path), region(*many))


class MacroTests(unittest.TestCase):
    """The "\\" of multi-line macros (D60-D63)."""

    def test_backslashes_go_on_the_tab_stop_after_the_widest_line(self) -> None:
        lines = ("#define FOO(a) \\", "    do { \\", "\tx = (a);\\", "    } while (0)")
        expected = ("#define FOO(a)  \\", "    do {        \\", "\tx = (a);    \\", "    } while (0)")
        self.assertEqual(format_source(region(*lines)), region(*expected))
        self.assertEqual(format_source(region(*expected)), region(*expected))
        # the last line does not count, the body does not change (D62)
        lines = ("  #  define A(x)  \\", "\\", "  x + a_very_long_name_here")
        expected = ("  #  define A(x)    \\", "                    \\", "  x + a_very_long_name_here")
        self.assertEqual(format_source(region(*lines)), region(*expected))

    def test_each_macro_is_a_line_group_and_the_other_lines_are_one(self) -> None:
        # D61, D63
        source = region(
            "#define A 1",
            "#define B(x) \\",
            "    {x} \\",
            "    + 1",
            "// c",
            "#define CC 2",
            "#define D \\",
            "    2",
        )
        expected = region(
            "#define A   1",
            "#define B(x)    \\",
            "    {x}         \\",
            "    + 1",
            "// c",
            "#define CC  2",
            "#define D   \\",
            "    2",
        )
        text, tables, skipped = align_regions(source)
        self.assertEqual((text, skipped), (expected, []))
        self.assertEqual([(table.line, table.changed) for table in tables], [(2, True), (3, True), (8, True)])
        self.assertEqual([table.line for table in align_regions(expected)[1]], [2, 3, 8])
        self.assertFalse(any(table.changed for table in align_regions(expected)[1]))
        # with other lines that fit no schema, only the macros are aligned
        source = region("x = 1;", "f(a, b);", "#define B \\", "    1")
        self.assertEqual(format_source(source), region("x = 1;", "f(a, b);", "#define B   \\", "    1"))
        # --tables-only leaves them alone
        self.assertEqual(align_regions(source, tables_only=True)[0], source)


class SwitchTests(unittest.TestCase):
    """``// aligny off`` and ``// aligny on`` (D41)."""

    TABLE = region("// a", "{1},")
    ALIGNED = region("//  a", "{   1   },")
    BROKEN = region("// a, b", "{1},")

    def test_spellings(self) -> None:
        for off in ("// aligny off", "//aligny  off ", "\t/* aligny off */", "// aligny off: by hand"):
            for on in ("// aligny on", "/* aligny on */", "// aligny on: again"):
                with self.subTest(off=off, on=on):
                    source = f"{off}\n{self.TABLE}{on}\n"
                    self.assertEqual(format_source(source + self.TABLE), source + self.ALIGNED)

    def test_other_comments_are_no_switch(self) -> None:
        for comment in ("// aligny offers", "// aligny off regions stay", "x; // aligny off", "// aligny on"):
            with self.subTest(comment=comment):
                self.assertEqual(format_source(f"{comment}\n{self.TABLE}"), f"{comment}\n{self.ALIGNED}")

    def test_off_without_on_lasts_to_the_end_of_the_file(self) -> None:
        source = f"// aligny off\n{self.TABLE}{self.BROKEN}// clang-format off\n"
        self.assertEqual(align_regions(self.TABLE + source)[0], self.ALIGNED + source)
        self.assertEqual(align_regions(source), (source, [], []))  # nothing reported

    def test_a_region_is_left_alone_if_aligny_is_off_in_any_part_of_it(self) -> None:
        inside = region("// a", "// aligny off", "{1},", "// aligny on", "{2},")
        ends_later = region("// a", "{1},", "// aligny off")
        for source in (inside, f"{ends_later}{self.TABLE}// aligny on\n"):
            with self.subTest(source=source):
                text, tables, skipped = align_regions(source + self.TABLE)
                self.assertEqual(text, source + self.ALIGNED)
                self.assertEqual(len(tables), 1)
                self.assertEqual(
                    [(note.line, note.reason, note.problems) for note in skipped],
                    [(1, '"aligny off" in this region', [])],
                )


class NewlineTests(unittest.TestCase):
    def test_crlf_and_missing_final_newline(self) -> None:
        source = "x;\r\n// clang-format off\r\n// a, b\r\n{1,2},\r\n// clang-format on"
        expected = "x;\r\n// clang-format off\r\n//  a   , b\r\n{   1   , 2 },\r\n// clang-format on"
        self.assertEqual(format_source(source), expected)

    def test_stdin_to_stdout_keeps_bytes(self) -> None:
        source = b"// clang-format off\r\n// a\r\n{1},\r\n// clang-format on\r\n"
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--stdin"], input=source, capture_output=True, check=True
        )
        self.assertEqual(
            result.stdout, b"// clang-format off\r\n//  a\r\n{   1   },\r\n// clang-format on\r\n"
        )


class FileModeTests(unittest.TestCase):
    def test_file_argument_is_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "table.c"
            shutil.copyfile(CONFORMANT_INPUT, path)
            self.assertEqual(main([str(path)]), 0)
            self.assertEqual(path.read_bytes(), CONFORMANT_EXPECTED.read_bytes())

    def test_missing_file_reports_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main([str(Path(tmp) / "missing.c")]), 2)
        self.assertIn("file not found: ", err.getvalue())
        self.assertIn("missing.c", err.getvalue())

    def test_directory_argument_reports_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main([tmp]), 2)
        self.assertIn("not a file: ", err.getvalue())

    def test_unreadable_and_unwritable_files_report_errors(self) -> None:
        denied = PermissionError(13, "Permission denied")
        for method, message in (("read_bytes", "cannot read"), ("write_bytes", "cannot write")):
            with (
                self.subTest(method=method),
                tempfile.TemporaryDirectory() as tmp,
                contextlib.redirect_stderr(io.StringIO()) as err,
            ):
                path = Path(tmp) / "table.c"
                path.write_bytes(TABLE.encode())  # unaligned, so formatting writes it
                with mock.patch.object(Path, method, side_effect=denied):
                    self.assertEqual(main([str(path)]), 2)
                self.assertIn(f"aligny: {message} {path.resolve()}: Permission denied", err.getvalue())
                self.assertEqual(path.read_bytes(), TABLE.encode())

    def assert_usage_error(self, argv: list[str], message: str, tty: bool = False) -> None:
        with (
            mock.patch.object(aligny.sys, "stdin", mock.Mock(isatty=lambda: tty)),
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            main(argv)
        self.assertEqual(raised.exception.code, 2)
        self.assertIn(message, err.getvalue())

    def test_no_file_and_no_stdin_is_a_usage_error(self) -> None:
        self.assert_usage_error([], "no FILE given: pass FILE, --files LIST, or --stdin")

    def test_stdin_with_file_is_a_usage_error(self) -> None:
        self.assert_usage_error(["--stdin", "a.c"], "do not pass FILE or --files as well")

    def test_stdin_with_file_list_is_a_usage_error(self) -> None:
        self.assert_usage_error(["--stdin", "--files", "list.txt"], "do not pass FILE or --files as well")

    def test_assume_filename_without_stdin_is_a_usage_error(self) -> None:
        self.assert_usage_error(["--assume-filename", "a.c", "a.c"], "--assume-filename is for --stdin")

    def test_empty_assume_filename_is_a_usage_error(self) -> None:
        self.assert_usage_error(["--stdin", "--assume-filename", ""], "--assume-filename needs a file name")

    def test_stdin_from_terminal_is_a_usage_error(self) -> None:
        self.assert_usage_error(["--stdin"], "stdin is a terminal", tty=True)

    def test_ctrl_c_exits_without_traceback(self) -> None:
        with (
            mock.patch.object(aligny, "run", side_effect=KeyboardInterrupt),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(main(["table.c"]), 130)
        self.assertEqual(err.getvalue(), "aligny: interrupted\n")


TABLE = "// clang-format off\n// a, b\n{1,2},\n// clang-format on\n"
ALIGNED_TABLE = "// clang-format off\n//  a   , b\n{   1   , 2 },\n// clang-format on\n"


@contextlib.contextmanager
def working_directory(path: Path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


class DryRunAndVerboseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.first = self.tmp / "first.c"
        self.second = self.tmp / "second.c"
        self.plain = self.tmp / "plain.c"
        self.first.write_bytes(b"int x;\r\n" + TABLE.replace("\n", "\r\n").encode())
        self.second.write_bytes(ALIGNED_TABLE.encode())
        self.plain.write_bytes(b"int x;\n")

    def run_main(self, *args: str) -> tuple[int, str, str]:
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            status = main(list(args))
        return status, out.getvalue(), err.getvalue()

    def test_each_table_is_reported_at_its_header(self) -> None:
        self.assertEqual(
            align_tables("a\n" + TABLE + ALIGNED_TABLE)[1],
            [TableInfo(line=3, column=1, changed=True), TableInfo(line=7, column=1, changed=False)],
        )

    def test_header_column_counts_tabs(self) -> None:
        tabbed = "".join("\t" + line for line in TABLE.splitlines(True))
        self.assertEqual(align_tables(tabbed)[1], [TableInfo(line=2, column=5, changed=True)])

    def test_dry_run_reports_one_error_per_unaligned_table(self) -> None:
        before = self.first.read_bytes()
        status, out, err = self.run_main("--dry-run", str(self.first), str(self.second), str(self.plain))
        self.assertEqual(status, 1)
        self.assertEqual(self.first.read_bytes(), before)
        self.assertEqual(out, "")
        self.assertEqual(err, f"{self.first}:3:1: error: table should be aligned\n")

    def test_dry_run_is_quiet_when_everything_is_aligned(self) -> None:
        self.assertEqual(
            self.run_main("-n", str(self.second), str(self.plain), str(CONFORMANT_EXPECTED)), (0, "", "")
        )

    def test_verbose_dry_run_prints_status_per_file(self) -> None:
        status, out, err = self.run_main(
            "-n", "--verbose", str(self.first), str(self.second), str(self.plain)
        )
        self.assertEqual((status, out), (1, ""))
        self.assertEqual(
            err,
            "Aligny-formatting 3 files\n"
            f"Formatting [1/3] {self.first} ... ERROR (1 table, 0 line groups found)\n"
            f"{self.first}:3:1: error: table should be aligned\n"
            f"Formatting [2/3] {self.second} ... OK (1 table, 0 line groups found)\n"
            f"Formatting [3/3] {self.plain} ... SKIPPED (0 tables, 0 line groups found)\n",
        )

    def test_verbose_formatting_prints_status_per_file(self) -> None:
        status, out, err = self.run_main("--verbose", str(self.first), str(self.second), str(self.plain))
        self.assertEqual((status, out), (0, ""))
        self.assertEqual(
            err,
            "Aligny-formatting 3 files\n"
            f"Formatting [1/3] {self.first} ... OK (1 table, 0 line groups found, 1 aligned)\n"
            f"Formatting [2/3] {self.second} ... OK (1 table, 0 line groups found, 0 aligned)\n"
            f"Formatting [3/3] {self.plain} ... SKIPPED (0 tables, 0 line groups found)\n",
        )
        self.assertEqual(
            self.first.read_bytes(), b"int x;\r\n" + ALIGNED_TABLE.replace("\n", "\r\n").encode()
        )

    def test_table_count_is_plural(self) -> None:
        self.second.write_bytes((ALIGNED_TABLE * 2).encode())
        _, _, err = self.run_main("--verbose", str(self.second))
        self.assertEqual(
            err,
            f"Aligny-formatting 1 file\nFormatting [1/1] {self.second} ... OK (2 tables, 0 line groups found, 0 aligned)\n",
        )

    def test_errors_exit_with_2_and_win_over_unaligned_tables(self) -> None:
        missing = self.tmp / "missing.c"
        status, out, err = self.run_main("-n", "--verbose", str(self.first), str(missing))
        self.assertEqual((status, out), (2, ""))
        self.assertEqual(
            err,
            "Aligny-formatting 2 files\n"
            f"Formatting [1/2] {self.first} ... ERROR (1 table, 0 line groups found)\n"
            f"{self.first}:3:1: error: table should be aligned\n"
            f"Formatting [2/2] {missing} ... ERROR\n"
            f"aligny: file not found: {missing}\n",
        )

    def test_dry_run_on_stdin(self) -> None:
        command = [sys.executable, str(SCRIPT), "--stdin", "--dry-run"]
        failing = subprocess.run(command, input=TABLE.encode(), capture_output=True)
        self.assertEqual(
            (failing.returncode, failing.stdout, failing.stderr),
            (1, b"", b"<stdin>:2:1: error: table should be aligned\n".replace(b"\n", os.linesep.encode())),
        )
        passing = subprocess.run([*command, "--verbose"], input=ALIGNED_TABLE.encode(), capture_output=True)
        self.assertEqual(
            (passing.returncode, passing.stdout, passing.stderr.decode().strip()),
            (0, b"", "Formatting [1/1] <stdin> ... OK (1 table, 0 line groups found)"),
        )

    def test_assumed_filename_names_stdin_in_messages(self) -> None:
        command = [
            sys.executable,
            str(SCRIPT),
            "--stdin",
            "--dry-run",
            "--verbose",
            "--assume-filename",
            "src/a.c",
        ]
        result = subprocess.run(command, input=TABLE.encode(), capture_output=True)
        self.assertEqual(
            (result.returncode, result.stderr.decode().splitlines()),
            (
                1,
                [
                    "Formatting [1/1] src/a.c ... ERROR (1 table, 0 line groups found)",
                    "src/a.c:2:1: error: table should be aligned",
                ],
            ),
        )

    def test_verbose_on_stdin_keeps_stdout_clean(self) -> None:
        command = [sys.executable, str(SCRIPT), "--stdin", "--verbose"]
        result = subprocess.run(command, input=TABLE.encode(), capture_output=True, check=True)
        self.assertEqual(result.stdout, ALIGNED_TABLE.encode())
        self.assertEqual(
            result.stderr.decode().strip(),
            "Formatting [1/1] <stdin> ... OK (1 table, 0 line groups found, 1 aligned)",
        )

    def test_without_verbose_formatting_prints_nothing(self) -> None:
        self.assertEqual(self.run_main(str(self.first), str(self.second)), (0, "", ""))

    def test_a_table_left_unchanged_is_an_error(self) -> None:
        # D36, D38: always reported; a dry run exits with 1, formatting with 0
        self.plain.write_bytes(b"int x;\n// clang-format off\n// a, b, c\n{ 1, 2 },\n// clang-format on\n")
        errors = (
            f"{self.plain}:3:1: error: table left unchanged: the header has 3 labels, the rows need 2\n"
            "    3 | // a, b, c\n"
            "      | ^\n"
            f"{self.plain}:3:1: note: labels: a, b, c; values of the first row (line 4): 1, 2\n"
        )
        status = f"Aligny-formatting 1 file\nFormatting [1/1] {self.plain} ... "
        cases = {
            (): (0, errors),
            ("-n",): (1, errors),
            ("-v",): (0, status + "SKIPPED (0 tables, 0 line groups found)\n" + errors),
            ("-vv", "-n"): (1, status + "ERROR (0 tables, 0 line groups found)\n" + errors),
        }
        for args, (code, err) in cases.items():
            with self.subTest(args=args):
                self.assertEqual(self.run_main(*args, str(self.plain)), (code, "", err))

    def test_regions_without_a_table_are_noted_only_with_vv(self) -> None:
        self.plain.write_bytes(b"// clang-format off\n#define A 1\n// clang-format on\n")
        skipped = f"Aligny-formatting 1 file\nFormatting [1/1] {self.plain} ... SKIPPED (0 tables, 0 line groups found)\n"
        self.assertEqual(self.run_main("-v", str(self.plain)), (0, "", skipped))
        self.assertEqual(
            self.run_main("--verbose", "--verbose", str(self.plain)),
            (0, "", skipped + f"{self.plain}:1: info: no table or line group in this region\n"),
        )

    def test_dry_run_notes_each_fix_under_its_error(self) -> None:
        # D35: formatting would fix the table, so it is one that should be aligned
        self.plain.write_bytes(b"// clang-format off\n\n// a, b\n{ 1, 2 }\n// clang-format on\n")
        self.assertEqual(
            self.run_main("-n", str(self.plain)),
            (
                1,
                "",
                f"{self.plain}:3:1: error: table should be aligned\n"
                f"{self.plain}:2: note: formatting removes this blank line before the first row\n"
                f'{self.plain}:4:8: note: formatting adds "," after "}}"\n',
            ),
        )
        self.assertEqual(self.run_main(str(self.plain)), (0, "", ""))
        self.assertEqual(
            self.plain.read_bytes(), b"// clang-format off\n//  a   , b\n{   1   , 2 },\n// clang-format on\n"
        )

    def test_dry_run_reports_only_the_unaligned_tables(self) -> None:
        self.plain.write_bytes((ALIGNED_TABLE + TABLE).encode())
        line = ALIGNED_TABLE.count("\n") + 2  # TABLE's header is its second line
        self.assertEqual(
            self.run_main("-n", str(self.plain)),
            (1, "", f"{self.plain}:{line}:1: error: table should be aligned\n"),
        )

    def test_one_table_left_unchanged_makes_a_dry_run_exit_with_1(self) -> None:
        self.plain.write_bytes(b"// clang-format off\n{ 1 },\n// clang-format on\n")
        status, _, err = self.run_main("-n", "-v", str(self.second), str(self.plain))
        self.assertEqual(status, 1)
        self.assertEqual(
            err.splitlines()[:3],
            [
                "Aligny-formatting 2 files",
                f"Formatting [1/2] {self.second} ... OK (1 table, 0 line groups found)",
                f"Formatting [2/2] {self.plain} ... ERROR (0 tables, 0 line groups found)",
            ],
        )
        self.assertEqual(self.run_main(str(self.second), str(self.plain))[0], 0)

    def test_formatting_on_stdin_keeps_its_output_despite_errors(self) -> None:
        # the editor drops the output on a non-zero exit (D36)
        source = "int x;\n// clang-format off\n// a\n{ 1, 2 },\n// clang-format on\n" + TABLE
        for verbose in ([], ["-v"]):
            with self.subTest(verbose=verbose):
                command = [sys.executable, str(SCRIPT), "--stdin", *verbose]
                result = subprocess.run(command, input=source.encode(), capture_output=True)
                self.assertEqual(result.returncode, 0)
                self.assertTrue(result.stdout.decode().endswith(ALIGNED_TABLE))
                self.assertIn("<stdin>:3:1: error: table left unchanged:", result.stderr.decode())

    def test_tab_width_option(self) -> None:
        status, _, _ = self.run_main("--tab-width", "8", str(self.second))
        self.assertEqual(status, 0)
        self.assertEqual(self.second.read_bytes(), format_source(ALIGNED_TABLE, tab_width=8).encode())
        self.assertEqual(self.run_main("-n", "--tab-width", "8", str(self.second)), (0, "", ""))

    def test_version(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as raised:
            main(["--version"])
        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(out.getvalue(), f"aligny version {aligny.__version__}\n")

    def test_tab_width_must_be_positive(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as raised:
            main(["--tab-width", "0", str(self.first)])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("must be at least 1", err.getvalue())

    def test_dry_run_with_clang_format_is_a_usage_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as raised:
            main(["--dry-run", "--clang-format", "clang-format", str(self.first)])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("--dry-run checks only the table alignment", err.getvalue())


class WildcardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        for name in ("src/b.c", "src/a.c", "src/a.h", "src/sub/c.c", "src/[x].c"):
            (self.tmp / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / name).write_bytes(TABLE.encode())

    def expand(self, *names: str) -> tuple[list[str], list[str]]:
        with working_directory(self.tmp):
            files, unmatched = expand_files(list(names))
        return [path.as_posix() for path in files], unmatched

    def test_star_matches_sorted_files(self) -> None:
        self.assertEqual(self.expand("src/*.c"), (["src/[x].c", "src/a.c", "src/b.c"], []))

    def test_double_star_matches_subdirectories(self) -> None:
        self.assertEqual(self.expand("src/**/*.c")[0], ["src/[x].c", "src/a.c", "src/b.c", "src/sub/c.c"])

    def test_existing_name_is_never_a_pattern(self) -> None:
        self.assertEqual(self.expand("src/[x].c"), (["src/[x].c"], []))

    def test_duplicates_are_formatted_once(self) -> None:
        self.assertEqual(self.expand("src/a.c", "src/*.c")[0], ["src/a.c", "src/[x].c", "src/b.c"])

    def test_unmatched_pattern_is_an_error_but_other_files_are_formatted(self) -> None:
        with (
            working_directory(self.tmp),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(main(["src/*.cpp", "src/a.*"]), 2)
        self.assertEqual(err.getvalue(), "aligny: no file matches: src/*.cpp\n")
        self.assertEqual((self.tmp / "src/a.h").read_bytes(), ALIGNED_TABLE.encode())
        self.assertEqual((self.tmp / "src/b.c").read_bytes(), TABLE.encode())


class FileListTests(unittest.TestCase):
    """--files LIST: FILE names one per line, as clang-format's --files."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        for name in ("a.c", "src/b.c", "src/c.h", "src/d.c"):
            (self.tmp / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / name).write_bytes(TABLE.encode())

    def write_list(self, name: str, data: bytes) -> None:
        (self.tmp / name).parent.mkdir(parents=True, exist_ok=True)
        (self.tmp / name).write_bytes(data)

    def run_main(self, *argv: str) -> tuple[int, str]:
        with working_directory(self.tmp), contextlib.redirect_stderr(io.StringIO()) as err:
            code = main(list(argv))
        return code, err.getvalue()

    def formatted(self) -> list[str]:
        names = ("a.c", "src/b.c", "src/c.h", "src/d.c")
        return [name for name in names if (self.tmp / name).read_bytes() == ALIGNED_TABLE.encode()]

    def progress(self, stderr: str) -> list[str]:
        """The files of the progress lines, after the start line with their number (D40)."""
        start, *lines = stderr.splitlines()
        self.assertEqual(start, f"Aligny-formatting {len(lines)} files")
        return [line.split("] ")[1].split(" ...")[0].replace("\\", "/") for line in lines]

    def test_files_from_the_list_after_file_arguments(self) -> None:
        self.write_list("list.txt", b"src/b.c\r\n\r\n  \r\nsrc/*.h\r\n")
        code, err = self.run_main("--verbose", "a.c", "--files", "list.txt")
        self.assertEqual(code, 0)
        self.assertEqual(self.progress(err), ["a.c", "src/b.c", "src/c.h"])
        self.assertEqual(self.formatted(), ["a.c", "src/b.c", "src/c.h"])

    def test_names_are_relative_to_the_working_directory_not_the_list(self) -> None:
        self.write_list("lists/list.txt", b"src/d.c\n")
        self.assertEqual(self.run_main("--files=lists/list.txt"), (0, ""))
        self.assertEqual(self.formatted(), ["src/d.c"])

    def test_repeated_lists_are_all_read_and_duplicates_formatted_once(self) -> None:
        self.write_list("one.txt", b"src/b.c\na.c\n")
        self.write_list("two.txt", b"a.c\nsrc/d.c")
        code, err = self.run_main("--verbose", "--files", "one.txt", "--files", "two.txt")
        self.assertEqual(code, 0)
        self.assertEqual(self.progress(err), ["src/b.c", "a.c", "src/d.c"])

    def test_utf8_and_utf16_lists_with_byte_order_mark(self) -> None:
        self.write_list("utf8.txt", "a.c\n".encode("utf-8-sig"))
        self.write_list("utf16.txt", "src/b.c\r\n".encode("utf-16"))  # Windows PowerShell's ">"
        self.assertEqual(self.run_main("--files", "utf8.txt", "--files", "utf16.txt"), (0, ""))
        self.assertEqual(self.formatted(), ["a.c", "src/b.c"])

    def test_empty_list_formats_nothing(self) -> None:
        self.write_list("empty.txt", b"\r\n")
        self.assertEqual(self.run_main("--files", "empty.txt"), (0, ""))
        self.assertEqual(self.formatted(), [])

    def test_missing_list_is_an_error_but_other_files_are_formatted(self) -> None:
        code, err = self.run_main("a.c", "--files", "missing.txt")
        self.assertEqual(code, 2)
        self.assertRegex(err, r"^aligny: cannot read file list .*missing\.txt: ")
        self.assertEqual(self.formatted(), ["a.c"])

    def test_list_that_is_not_text_is_an_error(self) -> None:
        self.write_list("binary.txt", b"a.c\n\xff\xff\n")
        code, err = self.run_main("--files", "binary.txt")
        self.assertEqual(code, 2)
        self.assertIn("is not UTF-8 or UTF-16", err)
        self.assertEqual(self.formatted(), [])

    def test_missing_file_in_the_list_is_an_error_but_the_others_are_formatted(self) -> None:
        self.write_list("list.txt", b"a.c\nmissing.c\nsrc/*.cpp\nsrc/b.c\n")
        code, err = self.run_main("--files", "list.txt")
        self.assertEqual(code, 2)
        self.assertIn("aligny: no file matches: src/*.cpp\n", err)
        self.assertIn("file not found: ", err)
        self.assertEqual(self.formatted(), ["a.c", "src/b.c"])

    def test_dry_run_checks_the_listed_files(self) -> None:
        self.write_list("list.txt", b"a.c\n")
        code, err = self.run_main("--dry-run", "--files", "list.txt")
        self.assertEqual(code, 1)
        self.assertEqual(err, "a.c:2:1: error: table should be aligned\n")
        self.assertEqual(self.formatted(), [])


class ClangFormatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.exe = self.tmp / "tools" / "clang_format" / "clang-format.exe"
        self.exe.parent.mkdir(parents=True)
        self.exe.write_bytes(b"")
        self.exe.chmod(0o755)  # a program on POSIX; on Windows the .exe suffix decides
        self.source = self.tmp / "table.c"
        self.source.write_bytes(b"int  x=1;\n" + TABLE.encode())

    def fake_clang_format(self, returncode: int = 0, stdout: bytes = b"", stderr: bytes = b""):
        result = subprocess.CompletedProcess([], returncode, stdout, stderr)
        return mock.patch.object(subprocess, "run", return_value=result)  # aligny imports it when needed

    def test_relative_path_is_resolved_against_working_directory(self) -> None:
        with working_directory(self.tmp):
            self.assertEqual(resolve_executable("./tools/clang_format/clang-format.exe"), str(self.exe))
            if os.sep == "\\":
                self.assertEqual(resolve_executable(r"tools\clang_format\clang-format.exe"), str(self.exe))

    def test_missing_executable_is_an_error(self) -> None:
        missing = self.tmp / "tools" / "missing" / "clang-format.exe"
        with working_directory(self.tmp), self.assertRaises(FormatError) as raised:
            resolve_executable("./tools/missing/clang-format.exe")
        self.assertEqual(str(raised.exception), f"clang-format executable not found: {missing}")

    def test_bare_name_is_found_in_working_directory(self) -> None:
        local = self.tmp / "my-clang-format.exe"
        local.write_bytes(b"")
        local.chmod(0o755)
        with working_directory(self.tmp):
            self.assertEqual(resolve_executable("my-clang-format.exe"), str(local))

    def test_missing_bare_name_reports_both_places(self) -> None:
        with working_directory(self.tmp), self.assertRaises(FormatError) as raised:
            resolve_executable("foobar.exe")
        self.assertEqual(
            str(raised.exception),
            f"clang-format executable not found: foobar.exe (looked for {self.tmp / 'foobar.exe'} and on PATH)",
        )

    def test_bare_name_is_found_on_path(self) -> None:
        with working_directory(self.tmp), mock.patch.dict(os.environ, {"PATH": str(self.exe.parent)}):
            self.assertEqual(Path(resolve_executable("clang-format.exe")).resolve(), self.exe)

    def test_a_program_is_told_by_its_suffix_on_windows_and_its_x_bit_elsewhere(self) -> None:
        text = self.tmp / "notes.txt"
        with (
            mock.patch.object(aligny.os, "name", "nt"),
            mock.patch.dict(os.environ, {"PATHEXT": ".EXE;.CMD"}),
        ):
            self.assertTrue(aligny.is_executable(self.exe))
            self.assertFalse(aligny.is_executable(text))
        with mock.patch.object(aligny.os, "name", "posix"), mock.patch.object(aligny.os, "access") as access:
            access.return_value = False
            self.assertFalse(aligny.is_executable(self.exe))
        access.assert_called_once_with(self.exe, os.X_OK)

    def test_clang_format_that_cannot_run_is_an_error(self) -> None:
        with (
            working_directory(self.tmp),
            mock.patch.object(subprocess, "run", side_effect=OSError(8, "Exec format error")),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(main(["--clang-format", str(self.exe), "table.c"]), 2)
        self.assertIn(f"aligny: cannot run {self.exe}: Exec format error", err.getvalue())

    def test_clang_format_printing_nothing_is_an_error(self) -> None:
        before = self.source.read_bytes()
        with (
            working_directory(self.tmp),
            self.fake_clang_format(stdout=b""),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(main(["--clang-format", str(self.exe), "table.c"]), 2)
        self.assertIn("aligny: clang-format printed nothing", err.getvalue())
        self.assertEqual(self.source.read_bytes(), before)

    def test_directory_as_executable_is_an_error(self) -> None:
        with working_directory(self.tmp), self.assertRaisesRegex(FormatError, "is a directory"):
            resolve_executable("tools")

    def test_source_file_as_executable_is_an_error(self) -> None:
        # "--clang-format table.c other.c" with the clang-format path forgotten.
        with working_directory(self.tmp), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["--clang-format", "table.c", "table.c"]), 2)
        self.assertIn("is not a program", err.getvalue())
        self.assertIn("put FILE after it", err.getvalue())

    def test_missing_executable_stops_before_touching_files(self) -> None:
        before = self.source.read_bytes()
        with working_directory(self.tmp), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["--clang-format", "foobar.exe", "table.c"]), 2)
        self.assertIn("foobar.exe", err.getvalue())
        self.assertEqual(self.source.read_bytes(), before)

    def test_clang_format_runs_before_aligning(self) -> None:
        formatted = b"int x = 1;\n" + TABLE.encode()
        with working_directory(self.tmp), self.fake_clang_format(stdout=formatted) as run:
            self.assertEqual(main(["--clang-format", "./tools/clang_format/clang-format.exe", "table.c"]), 0)
        self.assertEqual(run.call_args.args[0], [str(self.exe), "--assume-filename=table.c"])
        self.assertEqual(self.source.read_bytes(), b"int x = 1;\n" + ALIGNED_TABLE.encode())

    def test_stdin_tells_clang_format_the_assumed_filename(self) -> None:
        formatted = b"int x = 1;\n" + TABLE.encode()
        stdin = io.TextIOWrapper(io.BytesIO(self.source.read_bytes()))
        stdout = io.TextIOWrapper(io.BytesIO())
        with (
            working_directory(self.tmp),
            mock.patch.object(aligny.sys, "stdin", stdin),
            mock.patch.object(aligny.sys, "stdout", stdout),
            self.fake_clang_format(stdout=formatted) as run,
        ):
            argv = ["--stdin", "--assume-filename", "src/table.c", "--clang-format", str(self.exe)]
            self.assertEqual(main(argv), 0)
        self.assertEqual(run.call_args.args[0], [str(self.exe), "--assume-filename=src/table.c"])
        self.assertEqual(stdout.buffer.getvalue(), b"int x = 1;\n" + ALIGNED_TABLE.encode())

    def test_stdin_without_assumed_filename_passes_no_name(self) -> None:
        stdin = io.TextIOWrapper(io.BytesIO(TABLE.encode()))
        with (
            mock.patch.object(aligny.sys, "stdin", stdin),
            mock.patch.object(aligny.sys, "stdout", io.TextIOWrapper(io.BytesIO())),
            self.fake_clang_format(stdout=TABLE.encode()) as run,
        ):
            self.assertEqual(main(["--stdin", "--clang-format", str(self.exe)]), 0)
        self.assertEqual(run.call_args.args[0], [str(self.exe)])

    def test_failing_clang_format_leaves_file_unchanged(self) -> None:
        before = self.source.read_bytes()
        with (
            working_directory(self.tmp),
            self.fake_clang_format(returncode=1, stderr=b"bad style"),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(main(["--clang-format", str(self.exe), "table.c"]), 2)
        self.assertIn("bad style", err.getvalue())
        self.assertEqual(self.source.read_bytes(), before)

    @needs_clang_format
    def test_real_clang_format_on_stdin(self) -> None:
        command = [sys.executable, str(SCRIPT), "--stdin", "--clang-format", str(CLANG_FORMAT)]
        source = b"int  x=1;\nint t[][2] = {\n" + TABLE.encode() + b"};\n"
        # Run in the temporary directory: no .clang-format there, so clang-format uses LLVM style.
        result = subprocess.run(command, input=source, capture_output=True, check=True, cwd=self.tmp)
        # clang-format indents the "off" marker; aligny then uses that indentation.
        expected = (
            "int x = 1;\nint t[][2] = {\n"
            + "".join("    " + line for line in ALIGNED_TABLE.splitlines(True))
            + "};\n"
        )
        self.assertEqual(result.stdout.decode(), expected)

    @needs_clang_format
    def test_style_is_found_from_the_assumed_filename(self) -> None:
        # The working directory has no .clang-format; the assumed file's directory has one.
        source = b"int main(void) { return 0; }\n"
        command = [sys.executable, str(SCRIPT), "--stdin", "--clang-format", str(CLANG_FORMAT)]
        project = subprocess.run(command, input=source, capture_output=True, check=True, cwd=STYLE_DIR)
        assumed = subprocess.run(
            [*command, "--assume-filename", str(STYLE_DIR / "main.c")],
            input=source,
            capture_output=True,
            check=True,
            cwd=self.tmp,
        )
        self.assertEqual(assumed.stdout.decode(), "int main(void)\n{\n    return 0;\n}\n")
        self.assertEqual(assumed.stdout, project.stdout)

    @needs_clang_format
    def test_like_lines_and_switches_after_clang_format(self) -> None:
        # clang-format leaves the region to aligny, and what "aligny off" protects to itself
        # (the markers are indented already: 23 keeps a comment before "off" where it is)
        source = (
            "void f(void) {\n"
            "    // clang-format off\na=1; // x\nbbbbb = 2;\n    // clang-format on\n"
            "y=1;\n"
            "    // aligny off\n    // clang-format off\na  =1;\nb = 2;\n    // clang-format on\n"
            "x=1;\n    // aligny on\n}\n"
        )
        command = [sys.executable, str(SCRIPT), "--stdin", "--clang-format", str(CLANG_FORMAT)]
        command += ["--assume-filename", str(STYLE_DIR / "main.c")]
        result = subprocess.run(command, input=source.encode(), capture_output=True, check=True)
        self.assertEqual(
            result.stdout.decode(),
            "void f(void)\n{\n"
            "    // clang-format off\n    a       = 1;    // x\n    bbbbb   = 2;\n    // clang-format on\n"
            "    y = 1;\n    // aligny off\n    // clang-format off\na  =1;\nb = 2;\n    // clang-format on\n"
            "    x = 1;\n    // aligny on\n}\n",
        )

    @needs_clang_format
    def test_rows_follow_marker_indent_from_project_style(self) -> None:
        # tests/data/clang_format/.clang-format sets IndentWidth: 4 and AlignArrayOfStructures: Left.
        # aligny aligns the rows to wherever clang-format put the "off" marker.
        table = (
            "    // clang-format off\n"
            "    //  name    , value\n"
            '    {   "temp"  , { .analog     = 21.5f }   },\n'
            '    {   "door"  , { .digital    = 1u    }   },\n'
            "    // clang-format on\n"
        )
        source = (
            "static const signal_t signals[] =\n{\n"
            "    // clang-format off\n    // name, value\n"
            '{ "temp", { .analog = 21.5f } },\n{ "door", { .digital = 1u } },\n'
            "    // clang-format on\n};\n"
            "int main(void)\n{\n"
            "// clang-format off\n// a\n{ 1 },\n// clang-format on\n"
            "return 0;\n}\n"
        )
        expected = (
            "static const signal_t signals[] = {\n" + table + "};\n"
            "int main(void)\n{\n"
            "    // clang-format off\n"
            "    //  a\n"
            "    {   1   },\n"
            "    // clang-format on\n"
            "    return 0;\n}\n"
        )
        command = [sys.executable, str(SCRIPT), "--stdin", "--clang-format", str(CLANG_FORMAT)]
        result = subprocess.run(
            command, input=source.encode(), capture_output=True, check=True, cwd=STYLE_DIR
        )
        self.assertEqual(result.stdout.decode(), expected)


if __name__ == "__main__":
    unittest.main()
