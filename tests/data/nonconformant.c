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

/* Scalar designated value instead of braces in a table. */
// clang-format off
// a
[A] = { 0 },
[B] = 1,
// clang-format on

/* Array of scalar designated values: no table (D24). */
// clang-format off
// a
[A] = 1,
[B] = 2,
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

/* Union column: a row's type has no header line. */
// clang-format off
// name, .cfg.digital pin, prio
{ "door", .cfg.digital = { 3 }, 1 },
{ "temp", .cfg.analog = { 0 }, 2 },
// clang-format on

/* Union column: one type with two different header lines. */
// clang-format off
// name, .cfg.digital pin, prio
{ "door", .cfg.digital = { 3 }, 1 },
// name, .cfg.digital port, prio
{ "lid", .cfg.digital = { 4 }, 1 },
// clang-format on

/* Union column: header lines with different labels outside the union. */
// clang-format off
// name, .cfg.digital pin, prio
{ "door", .cfg.digital = { 3 }, 1 },
// id, .cfg.digital pin, prio
{ "lid", .cfg.digital = { 4 }, 1 },
// clang-format on

/* Two union columns in one table. */
// clang-format off
// name, .a.x p, .b.y q
{ "door", .a.x = { 3 }, .b.y = { 1 } },
// clang-format on

/* Union column: rows with different unions. */
// clang-format off
// name, .a.x p, prio
// name, .b.x p, prio
{ "door", .a.x = { 3 }, 1 },
{ "lid", .b.x = { 3 }, 1 },
// clang-format on

/* Union column: a row with more items than its header has labels. */
// clang-format off
// name, .cfg.digital pin, prio
{ "door", .cfg.digital = { 3, 4 }, 1 },
{ "lid", .cfg.digital = { 3 }, 1 },
// clang-format on

/* Union column: a blank line between the header lines at the top. */
// clang-format off
// name, .cfg.digital pin, prio

// name, .cfg.analog channel, prio
{ "door", .cfg.digital = { 3 }, 1 },
// clang-format on

/* Union column: the header does not name the union above its first item. */
// clang-format off
// name, pin, prio
// name, pin, prio
{ "door", .cfg.digital = { 3 }, 1 },
// clang-format on

/* Union column: designated items inside the member. */
// clang-format off
// name, .cfg.digital pin, prio
{ "door", .cfg.digital = { .pin = 3 }, 1 },
// clang-format on

/* Union column: the header has no label for the member's items. */
// clang-format off
// name, prio
{ "door", .cfg.digital = { 3, 4 }, 1 },
// clang-format on

/* Several header lines without a union column. */
// clang-format off
// a, b
{ 1, 2 },
// a, b
{ 1, 2 },
// clang-format on

/* Union column: a nested struct inside a nested struct. */
// clang-format off
// name, .cfg.logical .in .sub a, b, c, prio
{ "door", .cfg.logical = { .in = { .sub = { 1, 2 }, 3 } }, 1 },
// clang-format on

/* Union column: an array element "[0] = { ... }" as an item of the member. */
// clang-format off
// name, .cfg.logical a, b, prio
{ "door", .cfg.logical = { [0] = { 1, 2 } }, 1 },
// clang-format on

/* Union column: two rows of one type, one with a nested struct, one without. */
// clang-format off
// name, .cfg.logical .in a, b, c, prio
{ "door", .cfg.logical = { .in = { 1, 2 }, 3 }, 1 },
{ "lid", .cfg.logical = { 1, 2, 3 }, 2 },
// clang-format on

/* A nested struct in a nested list outside a union column. */
// clang-format off
// name, .cfg .in a, b, c
{ "door", .cfg = { .in = { 1, 2 }, 3 } },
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
