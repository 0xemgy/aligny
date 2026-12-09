# AGENTS.md

Context for coding agents working on aligny. User-facing usage is in
[README.md](README.md); this file covers the rules, decisions and pitfalls behind it.

## Project

- `src/aligny.py` is the whole tool: one readable file, Python standard library only,
  Python 3.10+. It is copied into other projects and run directly
  (`python tools/aligny/aligny.py --stdin --clang-format ...` from VS Code), so keep it
  standalone: no runtime dependencies, no splitting into a package.
- It aligns tables inside `// clang-format off` / `// clang-format on` regions only.
  Everything else stays byte-for-byte unchanged, including line endings (CRLF/LF per line).
- Anything that is not a conformant table is left unchanged; never "fix" or partially
  format ambiguous input.

## Conformant table

A region holds exactly one table: a `// label, label, ...` header, then single-line rows
that all end with `,` (optionally followed by a `// ...` comment), all positional
`{ ... },` or all designated `[KEY] = { ... },`, with the same number of columns.
The header has one label per column, or one label per item of every nested-list column
(all or nothing); designated tables may have one extra leading label for the key. When
"key + one per column" and "one per item" give the same count, the key reading wins
(it was there first). Blank (or whitespace-only) lines are allowed between two rows only; they
are kept, emptied to their line ending, and the rows around them form one table.
Blank lines after `off`, between header and first row or before `on`, `/* */` after a
row, multi-line rows, `{}`, `{ 1, }`, declarations inside the region, nested `off`
markers and an `off` without `on` make the region (or the rest of the file)
non-conformant.

Cells may be plain values, nested lists `{ a, b }` (same item count in every row of the
column, items aligned) or nested designators `{ .member = value }` (every row of the
column must use them, always in braces; one member per cell). Any of these may be led by
a designator, `.member = value` or `[i] = value`, if every row of the column uses the
same one; different members per row (unions) must use `{ .member = value }`. Items of a
nested list are plain text: chained designators such as `.get.digital = x` pass as
items, but a simple `.get = x` next to other items is rejected.

## Alignment rules (the user's spec; keep them)

- Tab stops count from the start of the line; width 4 by default (`--tab-width`).
- `tab_stop(x)` is inclusive: a column already on a stop stays there.
- Commas and the row's closing `}` follow the inclusive rule: a comma may touch its value
  (`100000,`) and `}` may touch the last value (`22},`). Exactly one space after every comma.
- Nested lists `{ a, b }` use no tab stops: one space inside each brace, each item padded
  to the widest item in its position.
- Designated rows: `=` on the first tab stop at or after the widest `[KEY]` (`]=` is
  allowed), exactly one space between `=` and `{`, first value on the next tab stop.
- Positional rows: `{` on the indentation of the `off` marker;
  `first_col = tab_stop(base + len("// "))`. Do **not** change this to `base + 2`: the
  header's first label shares that column, and `+2` produces `//name` whenever `base + 2`
  is a tab stop (indent 2 or 6 with width 4). This was checked and decided; see git history.
- Nested `{ .member = value }`: `=` at least one space after the widest member (not
  inclusive, unlike top-level `]=`), inner `}` inclusive.
- Designated cells: `.member = ` (one space around `=`) leads the cell at the column
  start; the value after it is aligned as if its column started there.
- Per-item header labels switch the table to "braced rows" (the user specified this by
  hand in `conformant_expected.c` case 11): every braced cell (list or
  `{ .member = value }`, designated or not) is laid out like a row. `.config` then
  `=` on the inclusive tab stop (`.p=` may touch), `= {`, first item on the next tab stop;
  each item's comma and the closing `}` on the inclusive tab stop after the widest
  entry of that position, label included; next item two columns after the comma.
  Designated items (`.get.digital = x`, chains allowed) get `=` on the inclusive tab
  stop after the widest designator, value one space after. Labels sit above their
  items and header commas above the row commas; a first label starting with the
  column's designator (`.config is_used`) puts that word above the designator. Plain
  designated cells get `=` on the inclusive tab stop too. With one label per column,
  everything stays compact as above.
- Trailing `//` comments of rows start on a shared tab stop at least one space after `},`.
- Rows get the indentation of the `off` marker, whatever indentation they had.

## CLI behaviour

- FILE arguments are formatted in place (there is no `-i`); `--stdin` reads stdin and
  writes stdout (editor integration). Wildcards are expanded by aligny itself, because
  PowerShell and cmd do not.
- `--dry-run` writes nothing and prints one `FILE:LINE:COL: error: table should be
  aligned` per unaligned table, at its header line. It cannot be combined with
  `--clang-format`.
- `--verbose` prints `Formatting [n/N] FILE ... STATUS` with `OK (x tables found, y
  aligned)`, `SKIPPED (0 tables found)` or `ERROR (...)`; no aligned count in dry runs.
- All diagnostics and status lines go to stderr; stdout carries only `--stdin` output.
- Exit codes: 0 success, 1 unaligned tables in a dry run, 2 usage, file or clang-format
  errors (2 wins over 1; other files are still processed).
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
- Tests with a real clang-format use `$env:ALIGNY_CLANG_FORMAT`, else the venv's
  clang-format (`dev` group, pinned in `uv.lock`), else PATH; they skip without one, or
  fail if `ALIGNY_REQUIRE_CLANG_FORMAT=1` (CI). Coverage minimum is 90 %.
- clang-format quirk: with `AlignArrayOfStructures: Left`, versions 16 and 17 indent the
  markers of a table with 2+ rows by 2 instead of `IndentWidth`; 18+ use `IndentWidth`.
  The quirk test expects the indent per version.
- Python 3.10 is the floor and is tested in CI: no `tomllib` (that is why the dev group
  uses `coverage[toml]`), no 3.11+ syntax or stdlib. Before pushing, replay the CI test
  steps on 3.10, not just the tests:
  `uv run --isolated --python 3.10 coverage run -m unittest discover -s tests`.
- When writing expected output in tests, generate it with aligny and check the columns
  against the rules (e.g. with a small script printing comma positions) instead of
  counting by hand.

## Workflow and releases

- `main` is the default branch; work on a branch and merge through a pull request once
  CI is green (lint, tests on Ubuntu and Windows with Python 3.10 and 3.14, coverage).
- Never delete the `python-coverage-comment-action-data` branch: it holds the coverage
  badge and is updated by CI on every push to `main`.
- Release: raise `__version__` in `src/aligny.py` in a pull request, merge it, then on
  `main` create an annotated tag `vX.Y.Z` and the GitHub release
  (`gh release create vX.Y.Z --title "aligny X.Y.Z" --notes-file ...`).

## Agent pitfalls (seen in this repo on Windows)

- Do not pass Python source with escapes (`\n`, `\\`, backslash paths) through bash
  heredocs: they get mangled. Use the Edit tool, or write the script to a file first.
- In PowerShell, `... | Select-Object -First N` stops the pipeline early, so
  `$LASTEXITCODE` afterwards is meaningless; check exit codes with a full run.
  `Get-Content` drops line endings, so compare files as bytes, not via PowerShell strings.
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
