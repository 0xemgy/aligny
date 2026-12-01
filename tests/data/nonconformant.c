/* Nothing in this file is conformant: the whole file must come out unchanged. */

/* Not a table at all: code outside clang-format off/on is never touched. */
int untouched_outside[] = {1,2,  3};

/* Missing header comment. */
// clang-format off
{ 1, 2 },
{ 3, 4 },
// clang-format on

/* Header label count does not match the column count. */
// clang-format off
// a, b, c
{ 1, 2 },
// clang-format on

/* Last row does not end with a comma. */
// clang-format off
// a, b
{ 1, 2 },
{ 3, 4 }
// clang-format on

/* Designated and positional rows mixed. */
// clang-format off
// a, b
[A] = { 1, 2 },
{ 3, 4 },
// clang-format on

/* Rows with different column counts. */
// clang-format off
// a, b
{ 1, 2 },
{ 3 },
// clang-format on

/* Nested designator missing in one row of the column. */
// clang-format off
// name, value
{ "temp", { .analog = 21.5f } },
{ "door", { 1u } },
// clang-format on

/* Top-level nested designator missing in one row. */
// clang-format off
// name, value
{ "temp", .analog = 21.5f },
{ "door", 1u },
// clang-format on

/* Designated cells naming different members in one column (use braces for unions). */
// clang-format off
// name, value
{ "temp", .analog = 21.5f },
{ "door", .digital = 1u },
// clang-format on

/* Nested designators: one cell braced, the other not. */
// clang-format off
// name, value
{ "temp", { .analog = 21.5f } },
{ "valve", .digital = 0u },
// clang-format on

/* Several nested designators in one cell are not supported. */
// clang-format off
// name, point
{ "a", { .x = 1, .y = 2 } },
// clang-format on

/* Nested lists with different numbers of items (no variable-length arrays). */
// clang-format off
// call, list
{ FOO(1, 2), {3, 4} },
{ BAR((x), y), { 5 } },
// clang-format on

/* Empty nested list. */
// clang-format off
// a, list
{ 1, {} },
// clang-format on

/* Row split over several lines. */
// clang-format off
// a, b
{ 1,
  2 },
// clang-format on

/* Unterminated string literal. */
// clang-format off
// a, b
{ "oops, 2 },
// clang-format on

/* Blank line right after the "off" marker. */
// clang-format off

// a, b
{ 1, 2 },
{ 3, 4 },
// clang-format on

/* Blank line between the header and the first row. */
// clang-format off
// a, b

{ 1, 2 },
{ 3, 4 },
// clang-format on

/* Blank line right before the "on" marker. */
// clang-format off
// a, b
{ 1, 2 },
{ 3, 4 },

// clang-format on

/* Blank lines between rows do not make a table with a bad row conformant. */
// clang-format off
// a, b
{ 1, 2 },

{ 3 },
// clang-format on

/* Trailing block comment after a row (only "//" comments are allowed). */
// clang-format off
// a, b
{ 1, 2 }, /* note */
// clang-format on

/* Code after a row. */
// clang-format off
// a, b
{ 1, 2 }, { 3, 4 },
// clang-format on

/* Trailing comma inside the braces. */
// clang-format off
// a, b
{ 1, 2, },
// clang-format on

/* Empty value between commas. */
// clang-format off
// a, b, c
{ 1, , 3 },
// clang-format on

/* Designated cell without a value. */
// clang-format off
// name, value
{ "temp", .analog = },
// clang-format on

/* Two designators in one cell. */
// clang-format off
// name, value
{ "temp", .a = .b = 1 },
// clang-format on

/* Header fits neither one label per column nor one label per list item. */
// clang-format off
// a, x, y
{ 1, { 2, 3, 4 } },
// clang-format on

/* Scalar designated value instead of braces. */
// clang-format off
// a
[A] = 1,
// clang-format on

/* Declaration inside the region. */
// clang-format off
static const int t[][2] = {
// a, b
{ 1, 2 },
};
// clang-format on

/* Header contains an empty label. */
// clang-format off
// a, , b
{ 1, 2, 3 },
// clang-format on

/* Nested "off" marker before "on". */
// clang-format off
// a, b
// clang-format off
// a, b
{ 1, 2 },
// clang-format on

/* "off" without a matching "on" until the end of the file. */
// clang-format off
// a, b
{ 1, 2 },
