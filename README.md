# aligny

[![CI](https://github.com/0xemgy/aligny/actions/workflows/ci.yml/badge.svg)](https://github.com/0xemgy/aligny/actions/workflows/ci.yml)
[![Coverage](https://raw.githubusercontent.com/0xemgy/aligny/python-coverage-comment-action-data/badge.svg)](https://github.com/0xemgy/aligny/tree/python-coverage-comment-action-data)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Aligns C initializer tables, and other lines that share one schema, inside
`// clang-format off` / `// clang-format on` regions. Optionally runs clang-format first, so one command formats a whole file.
[`src/aligny.py`](src/aligny.py) is a single file that needs only the Python standard
library (3.10 or later): copy it into a project and run it, or install it as the
`aligny` command.

```c
static const isr_config_t isr_configs[] = {
    // clang-format off
    //  name    , cycle     , interrupt
    {   "10us"  , 10000     , ISR_CONFIG_HANDLE_10US    },
    {   "100us" , 100000    , ISR_CONFIG_HANDLE_100US   },
    // clang-format on
};
```

Commas, closing braces and `=` go on the first tab stop after the widest cell of their
column, so at least one space always precedes them (`100000    ,`); every comma is
followed by exactly one space.

A region is aligned only if it holds exactly one table: a `// label, label, ...`
header followed by single-line rows `{ ... },` or `[KEY] = { ... },`. Blank lines may
separate rows (they are kept). Slips with only one possible fix are fixed on the way:
blank lines before the first row or after the last one are removed, a missing `,` after
a row's `}` is added, an extra `,` before it or at the end of the header is removed, and
a `/* ... */` comment after a row becomes `// ...`. Cells may be nested lists `{ a, b }`, nested designators
`{ .member = value }`, or carry a designator `.member = value` that is the same in every
row of the column. The header has one label per column, or one per nested-list item
(the `[KEY]` of designated rows takes no label); then braced cells are laid out like rows, with their items on tab stops:

```c
    // clang-format off
    //  name    , .limits       min , max
    {   "temp"  , .limits   = { -40 , 125   }   },
    {   "rpm"   , .limits   = { 0   , 8000  }   },
    // clang-format on
```

One column may pick a union member per row, `.cfg.type = { ... }` with the same
`.cfg` in every row. Then the table has one header line per type, naming the type
above the designator (`.cfg.digital pin, ...`); a header with only `.cfg` labels every
type without one of its own. Header lines may also sit between rows and repeat, with
blank lines around them, but must agree on the labels of the other columns. Items are
aligned per type (types with
the same labels share positions), and the closing `}` lines up for every type:

```c
    // clang-format off
    //  name    , .cfg.digital      pin , inverted  , debounce_ms                   , prio
    //  name    , .cfg.analog       channel , scale , offset    , filter_len        , prio
    {   "door"  , .cfg.digital  = { 3   , false     , 20                        }   , 1     },
    {   "temp"  , .cfg.analog   = { 0       , 0.1f  , -40.0f    , 8             }   , 2     },
    // clang-format on
```

An item of a union member may itself be a struct, `.in_1 = { get_a, HIGH }`. The header
then has one label per item inside it, the first starting with its name
(`.in_1 get, level`), and it is laid out like a small row of its own:

```c
    // clang-format off
    //  name    , .cfg.single       get         , level                                                             , t_active
    //  name    , .cfg.logical      .in_1       get     , level     , .in_2     get     , level     , op            , t_active
    {   "bool"  , .cfg.single   = { get_bool    , HIGH                                                          }   , 10        },
    {   "logic" , .cfg.logical  = { .in_1   = { get_a   , HIGH  }   , .in_2 = { get_b   , LOW   }   , OP_AND    }   , 20        },
    // clang-format on
```

Spaces inside a label do not matter when header lines are compared. Anything else is left
unchanged, for example a row whose type has no header line or a struct inside such a
struct. `aligny --help` lists the options.

### Lines that share one schema

A region without a table is aligned too if all its lines of code follow the same schema:

- assignments, also with `+=`, `|=` etc., declarations with a value, and entries such as
  `[KEY] = 1,`, `.member = 1,` or `NAME = 1,` (the last one may lack its `,`)
- `#define NAME value`, also with parameters
- calls of one function with the same number of arguments, at least two (also X macros)
- one-line `if (...) { ... }` without `else`
- struct members, `type name;`, also with qualifiers, pointers, arrays, bitfields,
  attributes and macros in the type, each with a `/**< ... */` comment

```c
    // clang-format off
    cfg.id          = 0x123;    // CAN id
    cfg.baudrate    = 500000;   // bit/s
    // clang-format on

// clang-format off
#define CAN_ID          1               // foo
#define CAN_BAUDRATE    ((uint32_t)2)   // bar
#define CAN_OFFSET      (B - A)         // foobar
// clang-format on

    // clang-format off
    gpio_init(PORT_A    , 3     , OUTPUT    );  // LED
    gpio_init(PORT_B    , 12    , INPUT     );  // button
    // clang-format on

    // clang-format off
    if (mode == MODE_OFF)   { duty = 0;             }   // off
    if (speed > SPEED_MAX)  { speed = SPEED_MAX;    }   // limit
    // clang-format on

    // clang-format off
    uint32_t                handle;             /**< Handle */
    const motor_config_t   *config;             /**< Configuration */
    uint8_t                 buffer[8];          /**< Buffer */
    uint32_t                mode        : 3;    /**< Mode */
    // clang-format on
```

Blank lines and comment lines in between are kept, and the whole region is aligned
together. Everything else is left unchanged without an error (`-vv` notes it): a single
line of code, lines of different schemas, or a statement over several lines.
Struct members are the exception: if every line of a region is a member, each one must
have a `/**< ... */` comment (not `///<`), and a member without one is an error.
Function pointers, several names in one declaration and unnamed bitfields are no members.

The `\` of a macro over several lines go on the tab stop after its widest line (the last
one, without `\`, does not count); the rest of the macro is not changed. Each such macro
is a line group of its own, and the other lines of its region are aligned as above:

```c
// clang-format off
#define MOTOR_COUNT     2
#define MOTOR_INIT(m)                   \
    do {                                \
        (m)->speed = 0;                 \
        (m)->state = MOTOR_STATE_IDLE;  \
    } while (0)
#define MOTOR_MAX_SPEED 8000
// clang-format on
```

`--tables-only` turns all of this off, so that only tables are aligned.

### Switching aligny off

Nothing between `// aligny off` and `// aligny on` is changed or reported; without an
`on`, the rest of the file is left alone. clang-format does not know these markers and
formats such lines as usual. A region that contains lines switched off is left unchanged
as a whole. Like clang-format's markers, they stand on a line of their own, may be
written `/* aligny off */`, and take a reason: `// aligny off: aligned by hand`.

## Usage

```powershell
aligny --verbose src/a.c src/b.h                          # align in place
aligny "src/**/*.c" src/*.h                               # wildcards, also in PowerShell
aligny --files files.txt                                  # the files named in a list
aligny --clang-format tools/clang-format.exe src/a.c      # clang-format, then align
aligny --dry-run src/*.c                                  # check only
aligny --tables-only src/*.c                              # leave assignments, defines etc. alone
Get-Content src/a.c -Raw | aligny --stdin                 # stdin to stdout
Get-Content src/a.c -Raw | aligny --stdin --assume-filename src/a.c --clang-format clang-format
```

`aligny` is the installed command (`uv tool install .` in this repository); without
installing, run `python path/to/aligny.py` with the same arguments.

`--files LIST` reads more FILEs from a text file, one per line, like clang-format's
`--files`, so one list can drive both tools and long lists stay off the command line.
Relative names are taken from the working directory, not from the list's folder;
wildcards are expanded, blank lines skipped, and FILE arguments come first. The list may
be UTF-8 or UTF-16 with a byte order mark (what `>` writes in Windows PowerShell 5), and
`--files` may be given more than once. A list that cannot be read is an error (exit
status 2); the other files are still formatted.

`--dry-run` changes nothing. For each unaligned table it prints a GCC-style
`FILE:LINE:COLUMN: error: table should be aligned` (`lines should be aligned` for lines
that share one schema, at the first of them), pointing at the table's header
comment, with a note for each fix formatting would make
(`src/a.c:31:13: note: formatting adds "," after "}"`), and for each table aligny would
leave unchanged the errors shown below.
`--verbose` (`-v`) adds a line with the number of files, like clang-format's for
`--files` (not with `--stdin`), and one line per file:

```text
Aligny-formatting 3 files
Formatting [1/3] src/a.c ... ERROR (2 tables, 1 line group found)
src/a.c:29:3: error: table should be aligned
src/a.c:52:1: error: lines should be aligned
Formatting [2/3] src/b.c ... OK (1 table, 0 line groups found)
Formatting [3/3] src/c.h ... SKIPPED (0 tables, 0 line groups found)
```

A line group is a region whose lines share one schema; with `--tables-only` they are not
counted. When formatting, `OK` also says how many of both were changed, e.g.
`OK (3 tables, 1 line group found, 2 aligned)`. A table that aligny leaves unchanged is an error, with
the reason, at the line and column it is about, the line with the place marked, and the
fix as a note where it is clear. Dry runs and formatting both report it:

```text
src/a.c:42:5: error: table left unchanged: this row has 1 value, the first row (line 41) has 2
   42 | { 3 },
      |     ^
src/a.c:57:8: error: table left unchanged: the row does not end with "},"
   57 | { 3, 4 }
      |        ^
src/a.c:57:8: note: add "," after "}"
```

Every row with a problem gets an error, up to five per table. The levels follow GCC, so editors that read GCC output (such as CMake Tools in VS Code)
show each error as a problem of its own, with its note attached. A region that does not
look like a table at all (no line starts like a row, with `{` or `[KEY]`, and
`[KEY] = 5,` is a plain array, not a table) and whose lines share no schema is fine: `-vv`
notes it as
`FILE:LINE: info: no table or line group in this region`; `--verbose` keeps quiet about it.

All of this goes to stderr, so with `--stdin` stdout holds only the formatted source.
`--tab-width N` sets the tab stops (default 4).

Exit status: `0` success, `1` the dry run found unaligned tables or tables it would
leave unchanged, `2` usage, file or clang-format errors. Formatting exits with 0 even when
it leaves a table unchanged, so an editor still takes the formatted file.

`--clang-format` is resolved relative to the working directory (and on `PATH` for a
bare name). aligny passes each FILE's name to clang-format (`--assume-filename`), so
clang-format formats it as that file: the `.clang-format` is found from the file's
directory upwards, and file-name dependent settings apply. With `--stdin`, give the
name yourself with `--assume-filename NAME`; aligny also uses it instead of `<stdin>`
in its messages. Without it, clang-format uses the `.clang-format` found from the
working directory upwards.

## VS Code

With the [Custom Local Formatters](https://marketplace.visualstudio.com/items?itemName=jkillian.custom-local-formatters)
extension, add this to the workspace `.vscode/settings.json` of the project that uses
aligny. The command runs in the workspace root; adjust both paths to that project.

```jsonc
"customLocalFormatters.formatters": [
    {
        "command": "python tools/aligny/aligny.py --stdin --assume-filename \"${file}\" --clang-format ./tools/clang_format/clang-format.exe",
        "languages": ["c", "cpp"]
    }
],
"[c]": { "editor.defaultFormatter": "jkillian.custom-local-formatters" },
"[cpp]": { "editor.defaultFormatter": "jkillian.custom-local-formatters" }
```

## Development

The project uses [uv](https://docs.astral.sh/uv/). `uv sync` creates `.venv` with aligny
installed in editable mode and the `dev` tools pinned in `uv.lock` (clang-format for the
integration tests, coverage, ruff).

```powershell
uv sync
uv run python -m unittest discover -s tests -v    # tests
uv run coverage run -m unittest discover -s tests # tests with coverage, then:
uv run coverage combine; uv run coverage report   # fails below 100 %
uv run ruff check                                 # lint
uv run ruff format                                # format
```

Coverage also measures aligny when the tests run it as a separate process (`--stdin`,
real clang-format); `coverage combine` merges those measurements.

The tests that run a real clang-format use `$env:ALIGNY_CLANG_FORMAT` if set,
otherwise the clang-format next to the running Python (the venv), otherwise `PATH`.
Without one they are skipped, or fail if `$env:ALIGNY_REQUIRE_CLANG_FORMAT` is `1`
(set in CI); all other tests mock the clang-format call.
`tests/data/clang_format/.clang-format` is the project style those tests run with.

The tests expect the output of the clang-format version pinned in `uv.lock`; older
versions are not tested.

## CI

[.github/workflows/ci.yml](.github/workflows/ci.yml) runs ruff and the tests with
coverage on Linux and Windows with Python 3.10 and 3.14; each run shows its coverage
table in the job summary. A separate job uses
[python-coverage-comment-action](https://github.com/py-cov-action/python-coverage-comment-action)
to comment the coverage on pull requests and, on `main`, to update the badge in the
`python-coverage-comment-action-data` branch. No external service is involved.
Dependabot proposes weekly updates for `uv.lock` and the actions.

## License

[MIT](LICENSE)
