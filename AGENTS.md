# AGENTS.md

Context for coding agents working on aligny. User-facing usage is in
[README.md](README.md); this file covers the rules, decisions and pitfalls behind it.

## Project

- `src/aligny.py` is the whole tool: one readable file, Python standard library only,
  Python 3.10+. It is copied into other projects and run directly
  (`python tools/aligny/aligny.py --stdin --clang-format ...` from VS Code), so keep it
  standalone: no runtime dependencies, no splitting into a package.
- It aligns tables and like lines (see below) inside `// clang-format off` /
  `// clang-format on` regions only (D42: outside, clang-format already aligns
  assignments and defines, and `clang-format --dry-run` would reject aligny's result).
  Everything else stays byte-for-byte unchanged, including line endings (CRLF/LF per line).
- Anything that is not a conformant table is left unchanged; never "fix" or partially
  format ambiguous input.
- Speed: the editor runs aligny on every save, so for normal files the time is Python's
  startup. Keep `glob`, `shutil` and `subprocess` imported inside the functions that
  use them. Rows are scanned by one regex (`TOKEN_RE`) in `split_braced`, which finds
  the closing bracket and the top-level commas in one pass; each line is parsed once
  and shared by the plain and the union reading. Do not reintroduce per-character
  loops or repeated scans: a 2000-row table with 1000-character rows took 2.5 s that way
  (now 0.46 s).

## Conformant table

A region holds exactly one table: a `// label, label, ...` header, then single-line rows
that all end with `,` (optionally followed by a `// ...` comment), all positional
`{ ... },` or all designated `[KEY] = { ... },`, with the same number of columns.
The header has one label per column, or one label per item of every nested-list column
(all or nothing). The `[KEY]` of designated rows takes no label (D39; replacing the
old extra key label, which made "key + one per column" and "one per item" ambiguous
when both gave the same count). A header that would fit without its first label gets
the error `label 1 ("key") labels the [KEY] column, which takes no label`, with the
hint to remove it. Blank (or whitespace-only) lines are allowed between two rows only
(union tables: also around repeated headers, see below); they are kept, emptied to their
line ending, and the rows around them form one table.
Multi-line rows, `{}`, `{ 1, , 2 }`, `,,` in a header, code after a row, declarations
inside the region, nested `off` markers and an `off` without `on` make the region (or
the rest of the file) non-conformant.

Mechanical fixes (D34): what has exactly one fix is accepted and written correctly, so
formatting fixes it: blank lines before the first row (after `off`, between header and
first row, between the header lines at the top) and after the last row are removed; a
missing `,` after a row's `}` is added (only when nothing or a comment follows); an
extra `,` before a row's `}` (`{ 1, 2, }`) and at the end of a header (`// a, b,`) is
removed; a `/* c */` after a row becomes `// c`, but not Doxygen's `/** */` or `/*! */`
(their `//` form is a choice) nor two comments. A table is only formatted if all its
problems have such a fix; otherwise nothing in it changes. The parser records each fix
(`Problem`s in `Row.fixes`, `Line.fixes`, `Table.fixes`, `TableInfo.fixes`); a dry run
reports such a table as `error: table should be aligned`, with one `note: formatting
...` per fix under it (D35). Fixes in nested lists (`{ 1, { 2, 3, } }`) are not made.

Cells may be plain values, nested lists `{ a, b }` (same item count in every row of the
column, items aligned) or nested designators `{ .member = value }` (every row of the
column must use them, always in braces; one member per cell). Any of these may be led by
a designator, `.member = value` or `[i] = value`, if every row of the column uses the
same one; different members per row (unions) must use `{ .member = value }`. Items of a
nested list are plain text: chained designators such as `.get.digital = x` pass as
items, but a simple `.get = x` next to other items is rejected.

Union column (type punning; decided with the user as D3–D10): exactly one column (D7)
holds `.cfg.type = { a, b }` in every row, the same `.cfg`, the type free per row, the
items a nested list. Such a table may have several header lines: the first line is
one, the others anywhere between rows, repeats allowed. Every header line is complete
(D5) and all of them have the same labels for the other columns (D8), and
for the union a first label `.cfg.type first_item` (one type) or `.cfg first_item`
(every type without a header of its own, D3; rows always name their type). A type
with two different headers and a row whose type has no header (D4) or whose item
count differs are non-conformant. A header for a type no row uses is fine (D6).
Blank lines may sit anywhere after the first row, also around repeated headers (D9),
but not in the header lines at the top or before `on`. Several header lines without
a union column are non-conformant. The plain reading is tried first, but a label like
`.cfg.type pin` above `.cfg.type = ...` cells always means the union reading, also when
it would fit one label per column (D10).

Nested structs in a union member (D11–D16): an item of a union member may be
`.member = { a, b }` with plain items (D11; only in union columns, not in other nested
lists). The header gives it one label per inner item, the first starting with the
member's name, `.member a, b` (D12); without the name (`a, b`) it is conformant too,
and the label just sits above the first inner item (D16). Only one level (D14): `.a = { .b = { ... } }`,
`[0] = { ... }` and a simple `.x = 1` next to other items stay non-conformant. Rows of
one group must have the same nested structs at the same positions. Labels are compared
without the spaces inside them (D15): `.member     a` and `.member a` are the same label;
repeated headers come out like the first.

## Like lines

A region that does not look like a table (`holds_table`) is aligned if all its lines of
code follow one schema (D43, D47, D49; `align_like_lines`). A schema is the sequence of
fixed places where a line is cut, not a full tokenization, which would pull expressions
apart:

- assignment: cut at the first top-level `=` or compound operator. Also declarations,
  `[KEY] = 1,`, `.member = 1,` and enumerators. Ends with `;` or `,` on every line; the last
  `,` may be missing.
- `#define NAME value` (also with parameters). Defines without a value do not match.
- call: one function name (part of the schema) and the same number of arguments, at least
  two; X macros too. Different functions or one argument looked bad on the firmware's code.
- one-line `if (...) { ... }` without `else`; only the braces are aligned, not what is in
  them or in the condition (D47).
- struct member `type name;` with a mandatory `/**< ... */` comment (see below).

One-line `case`s are left out (D43). Each part starts on `stop_after` the widest part before
it, `;`/`,` follow directly (D44: `8000, // rpm`, unlike in tables), and trailing comments
(`//`, and `/* */` as written) share a tab stop. Blank and comment lines are kept and do not
split the region (D45). A single line of code stays unchanged (D48). Lines take the
indentation of the `off` marker, but `#define`s and the comments between them start in the
first column, where clang-format puts them outside of regions (D52).
A region that fits no schema is left unchanged without an error, only noted with `-vv`
(D46): such regions often hold code formatted by hand. Messages call a region of like lines
a line group and count it apart from the tables (`lines should be aligned`, D53;
`TableInfo.like_lines`). `--tables-only` turns line groups off (the user asked for a switch,
on by default).

`// aligny off` / `// aligny on` (D41): nothing between them changes or is reported, to the
end of the file without an `on`; clang-format still formats it. A region with any line
switched off is left alone as a whole.
The markers stand on a line of their own, never on clang-format's marker line (D50).
Patterns given by the user, such as `// aligny: REGEX` with a tab stop per group, were
considered and put off until the fixed schemas fall short on real code (D51).

### Struct members and `\` macros (D54-D64)

Trigger: a struct of `type name; /**< ... */` lines in an `off` region fit no schema.
Running clang-format with `ColumnLimit: 0` on the regions (`--lines`, whole file as
context) worked in 0.05 s, but the user found a second call per file too expensive in
bulk, and libclang would break the standard-library-only rule, so aligny parses these
lines itself (D58 c).

- Member schema (`split_member`, D54 a, D57 a): `[attributes/qualifiers/macros] type
  [*...] name [[...]...] [: N]; /**< ... */`. The name is the last word before the
  arrays, the bitfield's `:` and `;`; the type, with the insides of its brackets taken
  out, must match `MEMBER_TYPE_RE` (words, `word(...)`, leading `[[...]]`, `*`).
  Covered: plain, qualifiers, multi-word types, pointers, arrays (also `[]`), arrays of
  pointers, bitfields, `_Alignas`/`alignas`, leading attributes, macros in the type,
  `typeof`. Not covered: pointer to array, function pointers, several declarators,
  unnamed bitfields, nested struct/union, trailing attributes, `_Static_assert`, a macro
  as the whole member. A line starting with `[[` is no table row (`starts_like_row`).
- Pointers like clang-format (D55 a, D59 a): names on `stop_after` the widest type plus
  its hanging `*`s; the `*`s right before the name hang to its left (`* * p` becomes
  `**p`); a `*const`/`*restrict` right before the name stays with the type
  (`int *const          p;`). Bitfields: `:` on `stop_after` the widest name of all
  members (arrays included), one space, the width; members without one end at the name.
- The `/**< ... */` comment is mandatory (D56 a): if all lines of code of a region are
  members but one lacks it or has another kind (`///<`, `//`, `/* */`), the region is left
  unchanged with `error: line group left unchanged: ...` per member (`member_problems`,
  `Skipped.like_lines`), unlike D46. `///<` is not rewritten either (D64 b, unlike D34).
  Members among other lines fit no schema and get no error. A single member is no group
  (D48) and gets no error either (D65 a).
- `\` continuations (`macro_spans`, `align_macro`; D60, D61 a): a macro is a `#` line
  ending with `\` and the lines up to the first one without `\`. Each one's `\` go on
  `stop_after` its widest line with `\` (tabs expanded), like clang-format's
  `AlignEscapedNewlinesLeft` (the last line does not count) but on a tab stop; nothing
  else of it changes (D62 a). Other lines ending with `\` are no macro. A macro that does
  not end before `on` leaves the region unchanged. The other lines of the region are a
  line group as before; macros do not split it, and their lines never make a region
  look like a table (`holds_table`). Each macro counts as one line group (D63 a): in
  `line groups found`, as `lines should be aligned` in dry runs, and `--tables-only`
  turns it off.

## Alignment rules (the user's spec; keep them)

- Tab stops count from the start of the line; width 4 by default (`--tab-width`).
- `tab_stop(x)` is inclusive: a column already on a stop stays there. It places what
  starts a cell (the first value, an item after `{ `).
- Nothing touches the text before it (D18): every comma, `}` (of a row or a braced cell),
  `=` and `]=` that goes on a tab stop uses `stop_after(x)`, the first stop *after* the
  end of the widest text, so a value ending one column before a stop skips that stop:
  `100000  ,` not `100000,`, `22    },` not `22},`, `[LAST_INDEX]    =` not
  `[LAST_INDEX]=`. Exactly one space after every comma.
- Nested lists `{ a, b }` use no tab stops: one space inside each brace, each item padded
  to the widest item in its position.
- Designated rows: `=` on the first tab stop after the widest `[KEY]`, exactly one space
  between `=` and `{`, first value on the next tab stop.
- Positional rows: `{` on the indentation of the `off` marker;
  `first_col = tab_stop(base + len("// "))`. Do **not** change this to `base + 2`: the
  header's first label shares that column, and `+2` produces `//name` whenever `base + 2`
  is a tab stop (indent 2 or 6 with width 4). This was checked and decided; see git history.
- Nested `{ .member = value }`: `=` and the inner `}` on the tab stop after the widest
  member and value.
- Designated cells: `.member = ` (one space around `=`) leads the cell at the column
  start; the value after it is aligned as if its column started there.
- Per-item header labels switch the table to "braced rows" (the user specified this by
  hand in `conformant_expected.c` case 11): every braced cell (list or
  `{ .member = value }`, designated or not) is laid out like a row. `.config` then
  `=` on the tab stop after it, `= {`, first item on the next tab stop;
  each item's comma and the closing `}` on the tab stop after the widest
  entry of that position, label included; next item two columns after the comma.
  Designated items (`.get.digital = x`, chains allowed) get `=` on the tab
  stop after the widest designator, value one space after. Labels sit above their
  items and header commas above the row commas; a first label starting with the
  column's designator (`.config is_used`) puts that word above the designator. Plain
  designated cells get `=` on the tab stop after the designator too. With one label
  per column, everything stays compact as above.
- Union columns are always braced rows: `=` on the tab stop after the widest
  `.cfg.type` of rows and headers, `= {`, first item on the next tab stop. Types with
  the same item labels form a group, and each group's items are laid out as above;
  the closing `}` goes on the widest group's stop for every row, so the columns after
  it line up. Each header line puts its `.cfg.type` (or `.cfg`) above the designator
  and its group's labels above the items; repeated headers come out identical.
  A nested struct item is laid out like a braced row (D13): `=` on the tab
  stop after `.member`, `= {`, its items on tab stops with their labels above, the
  inner `}` on the stop after its widest last item, and the member's name
  above `.member`.
- Trailing `//` comments of rows start on a shared tab stop at least one space after `},`.
- Rows get the indentation of the `off` marker, whatever indentation they had.

## CLI behaviour

- FILE arguments are formatted in place (there is no `-i`); `--stdin` reads stdin and
  writes stdout (editor integration). Wildcards are expanded by aligny itself, because
  PowerShell and cmd do not.
- `--files LIST` (D26) reads FILE names one per line, like clang-format's `--files`:
  relative to the working directory, after the FILE arguments. Unlike clang-format (D27),
  blank lines are skipped, wildcards are expanded, a name listed twice is formatted
  once, every repeated `--files` is read (clang-format keeps the last), and a missing
  list is an error (clang-format silently reads stdin instead).
- `--dry-run` writes nothing and prints one `FILE:LINE:COL: error: table should be
  aligned` per unaligned table, at its header line. It cannot be combined with
  `--clang-format`.
- `--verbose` (`-v`, counted: `-vv` is level 2, D32) prints `Formatting [n/N] FILE ...
  STATUS` with `OK (x tables, y line groups found, z aligned)`, `SKIPPED (0 tables,
  0 line groups found)` (D53; no line groups with `--tables-only`) or `ERROR (...)`; no aligned count in dry runs. Before them it prints `Aligny-formatting N
  files` (D40), like clang-format's `Clang-formatting N files`, but also for FILE
  arguments, not only `--files`, and never with `--stdin`; N counts the files actually
  formatted (clang-format 23 says 3 for a list of two names).
- Tables left unchanged are errors, always reported, also without `--verbose` (D36,
  D38; replacing D17/D23/D31, and D37, which had formatting stay silent like
  clang-format). A dry run is a check, so it then exits with 1; formatting exits with 0,
  so the editor's formatter (Custom Local Formatters) keeps the output: on a non-zero
  exit it shows a popup and drops the whole result, clang-format's part included;
  stderr with exit 0 only goes to its output channel ("Possible issues"). The levels
  follow gcc, because editors group by them:
  CMake Tools' gcc parser (VS Code) attaches every `note:` to the diagnostic before it,
  makes `warning:`/`error:` problems of their own, `info:`/`remark:` Information, and
  drops other words (the old `hint:`). So nothing standalone may be a `note:`.
  - A region that looks like a table gets, per problem, `FILE:LINE:COL: error: table
    left unchanged: REASON` (D28), then the line with a clang-style `^~~~` marker (D19;
    columns count tabs like the editor, lines over 100 characters are cut around the
    column with `...`), then `FILE:LINE:COL: note: HINT` where a fix can be suggested
    (D20, D29; fixes without a choice are made instead, D34). Problems without a column
    (a table without rows) have no `:COL` and no excerpt.
    Reasons that compare with another line name it: `the first row (line 35)`.
    In a dry run, any such error makes the status line say `ERROR`.
  - Row-level problems (a line that is neither row nor header, value count, mixed
    `[KEY] =`, unsupported or differently shaped cells, union member problems) are
    collected for every row; at most 5 per table are shown, then the note `N more
    problems in this table not shown` (D22). Other problems stop at the first.
  - A region that does not look like a table gets only `FILE:LINE: info: no table or
    line group in this region` at its `off` marker (D21), and only with `-vv` (D30); it is no error.
    "Looks like a table" means a line of it starts like a row, with `{` or `[KEY]`
    (`holds_table`, D24), but `[KEY] = value` without `{` does not count: an array of
    plain values is no table (D33), but like lines. Comments do not count either, so code with a
    `// ...` comment stays a short info line, while a table with broken rows (also a
    single `[KEY] = 5,` row among braced ones) still gets the details. Marker problems
    (nested `off`, missing `on`) always do.
  Parsing raises `NotConformant` with a list of `Problem`s (reason, 1-based file line,
  0-based column, span, hint) instead of returning None; `parse_row` returns a `Problem`
  (cheap on the hot path). Columns and excerpts are computed only when a region fails
  (`row_layout`, `label_spans`), and only for the problems shown, so aligning conformant
  tables costs nothing extra; check with the benchmark. The union reading's reason wins
  over the plain reading's only if the union reading found a union column, or a header
  label names a column's union (`.cfg.type x`).
- All diagnostics and status lines go to stderr; stdout carries only `--stdin` output.
- Exit codes: 0 success, 1 unaligned tables or tables left unchanged in a dry run (D36),
  2 usage, file or clang-format errors (2 wins over 1; other files are still processed).
  Formatting never exits with 1.
- `--clang-format EXE` is resolved relative to the working directory, bare names also on
  PATH; on Windows it must have a PATHEXT suffix. clang-format reads stdin and gets
  `--assume-filename=NAME`: the FILE's path as given, or with `--stdin` the
  `--assume-filename NAME` option (only allowed with `--stdin`; it also replaces
  `<stdin>` in messages). clang-format finds `.clang-format` from NAME's directory
  upwards, and some style settings depend on the name; the user relies on this. Without
  a name (plain `--stdin`) the working directory is used.

## Development

```powershell
uv sync
uv run python -m unittest discover -s tests -v
uv run coverage run -m unittest discover -s tests; uv run coverage combine; uv run coverage report
uv run ruff check; uv run ruff format
```

- `tests/data/conformant_input.c` → `conformant_expected.c` covers every conformant case;
  `nonconformant.c` must come out unchanged. After an intended layout change, regenerate
  with `python src/aligny.py --stdin < tests/data/conformant_input.c > tests/data/conformant_expected.c`
  and review the diff case by case. The user edits these files by hand, too.
- Test data is CRLF on purpose and marked `-text` in `.gitattributes`; edit it with tools
  that keep CRLF (read/write bytes), not with ones that normalise line endings.
- `nonconformant.c` ends with the nested-`off` case and then an `off` without `on`, which
  swallows the rest of the file: insert new cases before `/* Nested "off" marker`, never
  append them, or they pass trivially. Check that each new case is rejected for the
  reason it is meant to test (`--verbose` prints it).
- `tests/data/nonconformant_notes.txt` is the `-vv` output for `nonconformant.c`,
  run from `tests/data`. After a change to reasons, hints or line numbers (new cases
  shift them), regenerate it from the repository root with
  `cd tests/data; uv run python ../../src/aligny.py -n -vv nonconformant.c 2> nonconformant_notes.txt; cd ../..`
  and review the diff case by case: each caret on the character at fault, each hint a
  fix that works.
- Tests with a real clang-format use `$env:ALIGNY_CLANG_FORMAT`, else the venv's
  clang-format (`dev` group, pinned in `uv.lock`), else PATH; they skip without one, or
  fail if `ALIGNY_REQUIRE_CLANG_FORMAT=1` (CI). Coverage must stay at 100 % (`fail_under`) on
  every CI runner: code that only one platform reaches (`os.name`) is tested on both by
  mocking.
- Only the clang-format pinned in `uv.lock` is tested, no older ones (user, 2026-12-14).
- Python 3.10 is the floor and is tested in CI: no `tomllib` (that is why the dev group
  uses `coverage[toml]`), no 3.11+ syntax or stdlib. Before pushing, replay the CI test
  steps on 3.10, not just the tests:
  `uv run --isolated --python 3.10 coverage run -m unittest discover -s tests`.
- clang-format 23.1.5 and markers: `// clang-format off: text` and
  `/* clang-format off */ // text` switch it off, `// clang-format off text` does not. It
  does not indent a comment directly before an `off` marker.
- Benchmark: `uv run python bench/bench.py` times the alignment in-process and whole
  `--stdin` runs on generated inputs (ordinary files, 2000-row union tables, also with
  ~1000-character rows). Compare with `main` via
  `git show main:src/aligny.py > old.py` and `--baseline old.py` (it also checks that
  both give the same output); add `--clang-format EXE` for runs with the firmware style.
  Its small/medium/large inputs are built from the blocks of `conformant_input.c`, so a
  branch that adds conformant cases stops with "the versions give different output";
  compare with those blocks left out (patch `bench.test_case_blocks`) and check that
  the new cases are the only difference.
  Run it before and after changes to parsing or layout, and on an idle machine. A 0 in its
  `tables` column means that the input is no longer conformant and nothing was aligned
  (happened after D39).
- When writing expected output in tests, generate it with aligny and check the columns
  against the rules (e.g. with a small script printing comma positions) instead of
  counting by hand.

## Workflow and releases

- `main` is the default branch; work on a branch and merge through a pull request once
  CI is green (lint, tests on Ubuntu and Windows with Python 3.10 and 3.14, coverage).
- Never delete the `python-coverage-comment-action-data` branch: it holds the coverage
  badge and is updated by CI on every push to `main`.
- Stacked pull requests (one based on another's branch): merged branches are kept, so
  GitHub never retargets a child PR. A child merged after its base branch went to `main`
  stays off `main` (happened with #21; #22 brought it over). Tell the user the merge
  order, and after merges check `git log origin/main..origin/BRANCH`.
- Coverage comments on pull requests from forks: their CI token is read-only, so the
  coverage job uploads the comment as an artifact and `coverage-comment.yml`
  (`workflow_run`, runs only from `main`) posts it. That workflow must never check out or
  run the pull request's code.
- Release: raise `__version__` in `src/aligny.py` in a pull request, merge it, then on
  `main` create an annotated tag `vX.Y.Z` and the GitHub release
  (`gh release create vX.Y.Z --title "aligny X.Y.Z" --notes-file ...`).

## Agent pitfalls (seen in this repo on Windows)

- Do not pass Python source with escapes (`\n`, `\\`, backslash paths) through bash
  heredocs: they get mangled. Use the Edit tool, or write the script to a file first.
- In PowerShell, `... | Select-Object -First N` stops the pipeline early, so
  `$LASTEXITCODE` afterwards is meaningless; check exit codes with a full run.
  `Get-Content` drops line endings, so compare files as bytes, not via PowerShell strings.
- PowerShell has no `<` input redirection (`aligny.py --stdin < file` is a parse error);
  use the Bash tool for that. `git commit -F -` with a here-string treats the message as
  a pathspec: write the message to a file and use `git commit -F FILE`.
- Before numbering a new decision, look up the highest D-number in AGENTS.md and the
  latest handover: numbers are project-wide (D25–D27 were once reused by mistake).
- `README.md` is committed with CRLF; `sed -i` in Git Bash rewrites it with LF (the whole
  file shows as changed). Edit it with the Edit tool, or restore CRLF before staging.
- `pip install --target` of the clang-format wheel contains a launcher and the real binary
  (`clang_format/data/bin/clang-format.exe`); use the real one.

## Conventions

- Small, well-named functions with type hints; ruff (config in `pyproject.toml`) must be
  clean. `__version__` in `src/aligny.py` is the only version source.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
  `type(optional scope): summary` with an imperative, lowercase summary of at most 72
  characters, e.g. `fix: keep CRLF in --stdin output`. Types: `feat`, `fix`, `docs`,
  `test`, `refactor`, `perf`, `style`, `build`, `ci`, `chore`. Mark breaking changes
  with `!` after the type (`feat!: ...`) and a `BREAKING CHANGE:` footer.
- Update the README when behaviour or options change; its example table must pass
  `python src/aligny.py -n README.md`.
- GitHub Actions: `astral-sh/setup-uv` and `python-coverage-comment-action` publish no
  floating major tags; reference full version tags (check they exist).
- The user sometimes relays suggestions from other assistants. Check them against the
  rules above and the tests, and say so when one conflicts, with concrete column examples.
