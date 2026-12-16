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

/* Blank lines between rows do not make a table with a bad row conformant. */
// clang-format off
// a, b
{ 1, 2 },

{ 3 },
// clang-format on

/* Trailing Doxygen block comment after a row: its "//" form is a choice. */
// clang-format off
// a, b
{ 1, 2 }, /**< note */
// clang-format on

/* Code after a row. */
// clang-format off
// a, b
{ 1, 2 }, { 3, 4 },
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

/* A label for the [KEY] column of designated rows, which takes none (D39). */
static const item_t keyed_items[] = {
    // clang-format off
    // key, name, value
    [ITEM_A] = { "a", 1 },
    [ITEM_B] = { "bb", 22 },
    // clang-format on
};

/* Union column: a label for the [KEY] column of designated rows (D39). */
static const io_t keyed_ios[IO_MAX] = {
    // clang-format off
    // key, .cfg pin, .get.digital
    [IO_DOOR] = { .cfg.digital = { 3, .get.digital = door_get } },
    // clang-format on
};

/* A single line of code: nothing to line it up with (D48). */
// clang-format off
// keep
x  =  1;
// clang-format on

/* Lines of different schemas: an assignment and a call. */
// clang-format off
x  =  1;
f(a,  b);
// clang-format on

/* Calls of different functions (D49). */
// clang-format off
f(a,  b);
g(a,  b);
// clang-format on

/* Calls with one argument (D49). */
// clang-format off
f(a );
f(bb );
// clang-format on

/* An "else" after a one-line "if" (D47). */
// clang-format off
if (a)  { b(); }
if (c)  { d(); } else { e(); }
// clang-format on

/* "aligny off" inside a region (D41). */
// clang-format off
// aligny off
// a, b
{1,2},
// aligny on
// clang-format on

/* "aligny off" around a region: no message at all (D41). */
/* aligny off */
// clang-format off
// a, b
{1,2},
{3},
// clang-format on
// aligny on: the next region is checked again

/* Struct members without a /**< ... */ comment, or with another kind (D56, D64). */
typedef struct
{
    // clang-format off
    uint32_t handle; /**< Handle */
    uint32_t count;
    uint32_t mode; ///< Mode
    uint32_t speed; // rpm
    // clang-format on
} motor_t;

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
