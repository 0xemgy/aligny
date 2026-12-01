/* Every table below is conformant and must be aligned. */
#include <stdint.h>

/* 1. Positional rows without indentation; marker indentation (2) is the base. */
static const isr_config_t isr_configs[] = {
  // clang-format off
  //    name    , cycle     , interruptaaaaaaaaaaaaaaaaaaa
  {     "10us"  , 10000     , ISR_CONFIG_HANDLE_10US        },
  {     "100usa", 100000    , ISR_CONFIG_HANDLE_100US       },
  {     "1ms"   , 1000000   , ISR_CONFIG_HANDLE_1MS         },
  {     "10ms"  , 10000000  , ISR_CONFIG_HANDLE_10MS        },
  // clang-format on
};

/* 2. Designated rows with a header label for the designator column. */
static const item_t items[ITEM_COUNT] = {
    // clang-format off
    // key          ,   name    , value
    [ITEM_A]        = { "a"     , 1     },
    [ITEM_LONGER]   = { "bb"    , 22    },
    [ITEM_B]        = { "ccc"   , 333   },
    // clang-format on
};

/* 3. Designated rows with labels for the value columns only. "[LAST_INDEX]" ends on
 *    stop 16, so "=" follows it without padding. */
static const uint8_t lut[4][2] = {
    // clang-format off
    //              lo  , hi
    [0]         = { 0x00, 0xFF  },
    [1]         = { 0x10, 0xEF  },
    [LAST_INDEX]= { 0x20, 0xDF  },
    // clang-format on
};

/* 4. Tab-stop boundaries: "[ABCDEFGH]" ends at 14, so "=" moves to stop 16;
 *    "abcdef" (8 wide) starts at 20 and ends on stop 28, so its comma follows without
 *    padding; the widest last value "22" ends on stop 32, so "}" follows directly. */
static const pair_t pairs[] = {
    // clang-format off
    // k        ,   a       , b
    [ABCDEFGH]  = { "abcdef", 1 },
    [X]         = { "a"     , 22},
    // clang-format on
};

/* 5. Nested expressions, literals with commas/braces and nested arrays. !!modified:
 *    every row's nested list has the same number of items. */
static const expr_t exprs[] = {
        // clang-format off
        //  call        , list      , text      , chr   , index
        {   FOO(1, 2)   , { 3, 4 }  , "a,}"     , ','   , a[1]      },
        {   BAR((x), y) , { 5, 6 }  , "\"q\""   , '\''  , b[2][3]   },
        // clang-format on
};

/* 6. Nested designated initializers: every row names the union member in braces;
 *    "=" and "}" inside the cells are aligned too. */
static const signal_t signals[] = {
  // clang-format off
  //    name    , value                     , scale
  {     "temp"  , { .analog     = 21.5f }   , 10    },
  {     "door"  , { .digital    = 1u    }   , 1     },
  {     "valve" , { .digital    = 0u    }   , 1     },
  // clang-format on
};

/* 6a. Nested designated initializers in the last column. */
static const signal_t signals_last[] = {
  // clang-format off
  //    name    , value
  {     "temp"  , { .analog     = 21.5f }   },
  {     "door"  , { .digital    = 1u    }   },
  {     "valve" , { .digital    = 0u    }   },
  // clang-format on
};

/* 7. Tab-indented marker: the base indentation is emitted as spaces. */
	// clang-format off
    //  id  , mask
    {   1   , 0x01  },
    {   2   , 0x02  },
	// clang-format on

/* 8. Trailing "//" comments start on a shared tab stop after "},"; rows without one
 *    get no trailing spaces. */
static const mode_t modes[] = {
    // clang-format off
    //  name        , flags
    {   "off"       , 0             },  // default
    {   "standby"   , F_LOW         },
    {   "run"       , F_LOW | F_HIGH},  //fast
    // clang-format on
};

/* 9. Blank lines between rows are kept (whitespace-only ones are emptied); the
 *    rows around them are aligned as one table. */
static const gpio_t gpios[] = {
    // clang-format off
    //  pin , mode
    {   1   , OUT       },
    {   12  , IN        },

    {   3   , IN_PULLUP },  // button


    {   4   , OUT       },
    // clang-format on
};

/* 10. Designated cells: every row of a column uses the same designator, which leads
 *     the aligned value (plain, nested list or nested designator). */
static const channel_t channels[] = {
    // clang-format off
    //  name, limits                , gain      , value
    {   "a" , .limits = { 0,   100 }, .gain = 1 , .value = { .analog    = 1.5f  }   },
    {   "bb", .limits = { -40, 85  }, .gain = 12, .value = { .digital   = 1u    }   },
    // clang-format on
};

/* 11. One header label per nested-list item: braced cells are laid out like rows,
 *     items on tab stops, labels above their items (".getter is_used" is split),
 *     "=" of item designators and "}" on tab stops, touching if they fit. */
static const io_config_t io_configs[IO_HANDLE_MAX] = {
    // clang-format off
    //                      name    , .getter       is_used , get                       , handle            ,   initial_value       ,   range min   , max
    [IO_HANDLE_START]   = { "START" , .getter   = { false   , .get.digital  = DONT_CARE , H_NONE        }   , { .digital= 0u    }   , { 0           , 1     }   },
    [IO_HANDLE_SPEED]   = { "SPEED" , .getter   = { true    , .get.analog   = speed_get , H_SPEED_SENSOR}   , { .analog = 0.0f  }   , { -100        , 100   }   },
    // clang-format on
};

/* 11a. Per-item labels with a label for the key column. */
static const range_t ranges[] = {
    // clang-format off
    // key  ,   name    ,   lo  , hi
    [R_A]   = { "a"     , { 1   , 2     }   },
    [R_LONG]= { "long"  , { 10  , 2000  }   },
    // clang-format on
};
