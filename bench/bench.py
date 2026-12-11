"""Benchmark aligny: the alignment alone (in-process) and whole --stdin runs (as an editor
runs it on save), with and without clang-format.

    uv run python bench/bench.py
    git show main:src/aligny.py > old.py; uv run python bench/bench.py --baseline old.py
    uv run python bench/bench.py --clang-format .venv/Lib/site-packages/clang_format/data/bin/clang-format.exe

The inputs are generated into a temporary directory (CRLF, like the firmware sources):
ordinary files built from the conformant test cases, and big tables with a union column,
nested lists and chained item designators. clang-format runs as if the file were in
tests/data/clang_format, so the firmware's style applies. With --baseline, the runs of
both versions alternate, so the machine's noise hits both alike; the outputs must match.
"""

from __future__ import annotations

import argparse
import importlib.util
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

REPO = Path(__file__).resolve().parent.parent
STYLE_DIR = REPO / "tests" / "data" / "clang_format"

FILLER = """\
static int filler_{n}(int a, int b)
{{
    int result = 0;
    for (int i = 0; i < a; i++) {{
        if ((i % 3) == 0) {{
            result += b * i;
        }} else {{
            result -= helper_{n}(i, b);
        }}
    }}
    return result;
}}

"""

UNION_HEADERS = [
    "// key, name, .cfg.digital pin, inverted, .get.digital, range min, max, prio",
    "// key, name, .cfg.analog channel, scale, offset, .get.analog, range min, max, prio",
    "// key, name, .cfg.pwm timer, channel, freq_hz, duty, .set.pwm, range min, max, prio",
]
CALIB = 50  # items of the nested list that makes the rows of long2000.c long


# --------------------------------------------------------------------------- inputs


def test_case_blocks() -> list[str]:
    """The declarations of conformant_input.c that hold a region."""
    source = (REPO / "tests" / "data" / "conformant_input.c").read_bytes().decode()
    return [block for block in re.split(r"\r?\n(?=/\* \d)", source) if "clang-format off" in block]


def plain_table(rows: int) -> str:
    """A designated table with a nested list and trailing comments."""
    rng = random.Random(0)
    lines = ["static const motor_cfg_t motor_cfgs[] = {", "    // clang-format off"]
    lines.append("    // key, name, cycle, pins, handler")
    for r in range(rows):
        key = f"[MOTOR_{r}_{'X' * rng.randint(0, 8)}]"
        cycle = rng.randint(1, 10 ** rng.randint(1, 7))
        pins = f"{{ {rng.randint(0, 99)}, {rng.randint(0, 999)} }}"
        lines.append(
            f'    {key} = {{ "m{r}", {cycle}, {pins}, handle_{r}_{"y" * rng.randint(0, 6)} }}, // row {r}'
        )
    return "\n".join([*lines, "    // clang-format on", "};", ""]) + "\n"


def union_row(r: int, rng: random.Random) -> str:
    """One unaligned row; the union column picks one of three types."""
    kind = rng.randrange(3)
    key = f"[IO_{r}_{'X' * rng.randint(0, 10)}]"
    name = f'"io{r}{"_" * rng.randint(0, 5)}"'
    if kind == 0:
        pin, inverted = rng.randint(0, 99), rng.choice(["true", "false"])
        cfg = f".cfg.digital = {{ {pin}, {inverted}, .get.digital = dig_get_{r} }}"
    elif kind == 1:
        scale, offset = f"{rng.random():.3f}f", f"{-rng.randint(0, 99)}.0f"
        cfg = f".cfg.analog={{{rng.randint(0, 15)},{scale}, {offset}, .get.analog = ana_get_{r}}}"
    else:
        timer, channel, freq = f"TIM{rng.randint(1, 17)}", rng.randint(1, 4), f"{rng.randint(1, 50) * 1000}u"
        cfg = f".cfg.pwm = {{ {timer}, {channel}, {freq}, {rng.randint(0, 100)}, .set.pwm = pwm_set_{r} }}"
    span = f"{{ {-rng.randint(0, 1000)}, {rng.randint(0, 10 ** rng.randint(1, 6))} }}"
    comment = f"  // {('digital', 'analog', 'pwm')[kind]} {r}" if rng.random() < 0.3 else ""
    return f"    {key} = {{ {name}, {cfg}, {span}, {rng.randint(0, 9)} }},{comment}"


def long_columns(rng: random.Random) -> str:
    """A long string with commas and braces in it, and a nested list of CALIB items."""
    text = '"' + ", ".join(f"{{part {k}: {rng.randint(0, 999)}}}" for k in range(rng.randint(8, 12))) + '"'
    items = [
        rng.choice(
            [
                f"SCALE({rng.randint(0, 999)}, {rng.randint(1, 9)})",
                f"(int16_t){-rng.randint(0, 9999)}",
                f"0x{rng.randint(0, 0xFFFF):04X}u",
                f"'{rng.choice('a,}{b')}'",
            ]
        )
        for _ in range(CALIB)
    ]
    return f"{text}, {{ {', '.join(items)} }}"


def union_table(rows: int, long: bool) -> str:
    """A designated table with a union column of three types, chained item designators,
    a nested list, header lines repeated between rows and blank lines around them.
    With ``long``, every row also gets a long string and a 50-item list (~1000 characters
    after alignment)."""
    rng = random.Random(7 if long else 42)
    headers = UNION_HEADERS
    if long:
        labels = ", ".join(f"c{k}" for k in range(CALIB))
        headers = [header.replace(", prio", f", text, {labels}, prio") for header in headers]
    lines = ["static const io_t ios[IO_MAX] = {", "    // clang-format off", *(f"    {h}" for h in headers)]
    for r in range(rows):
        if r and r % 250 == 0:
            lines += ["", f"    {headers[0]}", ""]
        row = union_row(r, rng)
        if long:
            body, end, comment = row.rpartition("},")
            head, _, prio = body.rpartition(",")
            row = f"{head}, {long_columns(rng)},{prio}{end}{comment}"
        lines.append(row)
    return "\n".join([*lines, "    // clang-format on", "};", ""]) + "\n"


def source_file(tables: int, fillers_per_table: int) -> str:
    """Ordinary code with the test cases' tables spread over it."""
    blocks = test_case_blocks()
    parts = []
    for t in range(tables):
        parts.append(blocks[t % len(blocks)].replace("[]", f"_{t}[]", 1) + "\n\n")
        parts += [FILLER.format(n=t * fillers_per_table + k) for k in range(fillers_per_table)]
    return "".join(parts)


INPUTS: dict[str, Callable[[], str]] = {
    "small.c": lambda: source_file(2, 10),  # a typical source file
    "medium.c": lambda: source_file(20, 5),
    "large.c": lambda: source_file(200, 5),
    "plain1000.c": lambda: plain_table(1000),
    "union2000.c": lambda: union_table(2000, long=False),
    "long2000.c": lambda: union_table(2000, long=True),
}
# clang-format takes minutes on long2000.c with the firmware style (it grows faster than
# linearly with the rows), so the clang-format runs leave it out.
SLOW_FOR_CLANG_FORMAT = {"long2000.c"}


def write_inputs(directory: Path) -> dict[str, Path]:
    paths = {}
    for name, make in INPUTS.items():
        text = ("#include <stdint.h>\n\n" + make()).replace("\r\n", "\n").replace("\n", "\r\n")
        paths[name] = directory / name
        paths[name].write_bytes(text.encode())
    return paths


# --------------------------------------------------------------------------- runs


def load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


def median_ms(run: Callable[[], object], reps: int) -> float:
    times = []
    for _ in range(reps):
        start = time.perf_counter()
        run()
        times.append(time.perf_counter() - start)
    return statistics.median(times) * 1000


def stdin_run(script: Path, data: bytes, extra: list[str]) -> Callable[[], bytes]:
    command = [sys.executable, str(script), "--stdin", *extra]
    return lambda: subprocess.run(command, input=data, capture_output=True, check=True).stdout


def row(cells: list[str]) -> str:
    return "".join(f"{cell:>16}" if k else f"{cell:16}" for k, cell in enumerate(cells))


def outcome(text: str, tables: list) -> tuple:
    """What two versions must agree on: the text and where the tables are."""
    return text, tuple((table.line, table.column, table.changed) for table in tables)


def in_process(versions: dict[str, Path], inputs: dict[str, Path], reps: int) -> None:
    modules = {label: load(path, f"aligny_{label}") for label, path in versions.items()}
    print(f"alignment only, in-process (median ms of {reps})")
    print(row(["input", *modules, "tables"]))
    for name, path in inputs.items():
        text = path.read_bytes().decode()
        # the TableInfo classes of two modules never compare equal, and may differ in fields
        results = [outcome(*module.align_tables(text)) for module in modules.values()]
        if len(set(results)) > 1:
            sys.exit(f"the versions give different output for {name}")
        times = [f"{median_ms(lambda m=m, t=text: m.align_tables(t), reps):.1f}" for m in modules.values()]
        tables = len(next(iter(modules.values())).align_tables(text)[1])
        print(row([name, *times, str(tables)]), flush=True)


def whole_process(
    versions: dict[str, Path], inputs: dict[str, Path], clang_format: str | None, reps: int
) -> None:
    print(f"\nwhole --stdin runs (median ms of {reps}, versions alternating)")
    print(row(["input", "mode", *versions, *(["clang-format"] if clang_format else [])]))
    for name, path in inputs.items():
        data = path.read_bytes()
        modes: list[tuple[str, list[str]]] = [("aligny only", [])]
        if clang_format and name not in SLOW_FOR_CLANG_FORMAT:
            assumed = str(STYLE_DIR / name)
            modes.append(("+clang-format", ["--clang-format", clang_format, "--assume-filename", assumed]))
        for mode, extra in modes:
            runs = [stdin_run(script, data, extra) for script in versions.values()]
            if clang_format and extra:
                command = [clang_format, f"--assume-filename={STYLE_DIR / name}"]
                runs.append(
                    lambda c=command, d=data: subprocess.run(c, input=d, capture_output=True, check=True)
                )
            times: list[list[float]] = [[] for _ in runs]
            for _ in range(reps):
                for k, run in enumerate(runs):
                    times[k].append(median_ms(run, 1))
            cells = [f"{statistics.median(t):.0f}" for t in times]
            if clang_format and not extra:
                cells.append("")
            print(row([name, mode, *cells]), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--baseline", type=Path, help="an older aligny.py to compare with")
    parser.add_argument("--clang-format", metavar="EXE", help="also time runs with this clang-format")
    parser.add_argument("--reps", type=int, default=10, help="runs per measurement (default: 10)")
    args = parser.parse_args()
    if args.clang_format:  # also run directly, where Windows does not find relative paths
        args.clang_format = shutil.which(args.clang_format) or str(Path(args.clang_format).resolve())
    versions = {"current": REPO / "src" / "aligny.py"}
    if args.baseline:
        versions = {"baseline": args.baseline.resolve(), **versions}
    with tempfile.TemporaryDirectory() as directory:
        inputs = write_inputs(Path(directory))
        in_process(versions, inputs, args.reps)
        whole_process(versions, inputs, args.clang_format, args.reps)


if __name__ == "__main__":
    main()
