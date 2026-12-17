/* Every table below is conformant and must be aligned. */
#include <stdint.h>

/* 1. Positional rows without indentation; marker indentation (2) is the base. */
static const isr_config_t isr_configs[] = {
  // clang-format off
  //    name        , cycle     , interruptaaaaaaaaaaaaaaaaaaa
  {     "10us"      , 10000     , ISR_CONFIG_HANDLE_10US        },
  {     "100usa"    , 100000    , ISR_CONFIG_HANDLE_100US       },
  {     "1ms"       , 1000000   , ISR_CONFIG_HANDLE_1MS         },
  {     "10ms"      , 10000000  , ISR_CONFIG_HANDLE_10MS        },
  // clang-format on
};

/* 2. Designated rows: the [KEY] column takes no header label, any indentation and spacing
 *    is replaced. */
static const item_t items[ITEM_COUNT] = {
    // clang-format off
    //                  name    , value
    [ITEM_A]        = { "a"     , 1     },
    [ITEM_LONGER]   = { "bb"    , 22    },
    [ITEM_B]        = { "ccc"   , 333   },
    // clang-format on
};

/* 3. Designated rows with labels for the value columns only. "[LAST_INDEX]" ends on
 *    stop 16, so "=" skips it and goes to stop 20. */
static const uint8_t lut[4][2] = {
    // clang-format off
    //                  lo      , hi
    [0]             = { 0x00    , 0xFF  },
    [1]             = { 0x10    , 0xEF  },
    [LAST_INDEX]    = { 0x20    , 0xDF  },
    // clang-format on
};

/* 4. Tab-stop boundaries: "[ABCDEFGH]" ends at 14, so "=" moves to stop 16;
 *    "abcdef" (8 wide) starts at 20 and ends on stop 28, so its comma skips to stop
 *    32; the widest last value "22" ends on stop 36, so "}" skips to stop 40. */
static const pair_t pairs[] = {
    // clang-format off
    //              a           , b
    [ABCDEFGH]  = { "abcdef"    , 1     },
    [X]         = { "a"         , 22    },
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
    {   "off"       , 0                 },  // default
    {   "standby"   , F_LOW             },
    {   "run"       , F_LOW | F_HIGH    },  //fast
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
    //  name    , limits                    , gain          , value
    {   "a"     , .limits = { 0,   100 }    , .gain = 1     , .value = { .analog    = 1.5f  }   },
    {   "bb"    , .limits = { -40, 85  }    , .gain = 12    , .value = { .digital   = 1u    }   },
    // clang-format on
};

/* 11. One header label per nested-list item: braced cells are laid out like rows,
 *     items on tab stops, labels above their items (".getter is_used" is split),
 *     "=" of item designators and "}" on tab stops, at least one space after. */
static const io_config_t io_configs[IO_HANDLE_MAX] = {
    // clang-format off
    //                      name    , .getter       is_used , get                       , handle                ,   initial_value           ,   range min   , max
    [IO_HANDLE_START]   = { "START" , .getter   = { false   , .get.digital  = DONT_CARE , H_NONE            }   , { .digital    = 0u    }   , { 0           , 1     }   },
    [IO_HANDLE_SPEED]   = { "SPEED" , .getter   = { true    , .get.analog   = speed_get , H_SPEED_SENSOR    }   , { .analog     = 0.0f  }   , { -100        , 100   }   },
    // clang-format on
};

/* 11a. Per-item labels in designated rows: one per item, none for the key, so "name"
 *     goes above the first value. */
static const range_t ranges[] = {
    // clang-format off
    //              name    ,   lo  , hi
    [R_A]       = { "a"     , { 1   , 2     }   },
    [R_LONG]    = { "long"  , { 10  , 2000  }   },
    // clang-format on
};

/* 12. A union column: every row picks a member (".cfg.digital = { ... }"); each
 *     type has its own header line. Items are aligned per type, "}" on the widest
 *     type's stop, so the columns after the union line up again. */
static const sensor_t sensors[] = {
    // clang-format off
    //  name    , .cfg.digital      pin , inverted  , debounce_ms                   , prio
    //  name    , .cfg.analog       channel , scale , offset    , filter_len        , prio
    {   "door"  , .cfg.digital  = { 3   , false     , 20                        }   , 1     },
    {   "temp"  , .cfg.analog   = { 0       , 0.1f  , -40.0f    , 8             }   , 2     },
    {   "valve" , .cfg.digital  = { 12  , true      , 5                         }   , 3     },
    // clang-format on
};

/* 12a. Header lines may sit between rows and repeat; the layout is the same. */
static const sensor_t sensors_repeated[] = {
    // clang-format off
    //  name    , .cfg.digital      pin , inverted  , debounce_ms                   , prio
    {   "door"  , .cfg.digital  = { 3   , false     , 20                        }   , 1     },
    {   "valve" , .cfg.digital  = { 12  , true      , 5                         }   , 3     },
    //  name    , .cfg.analog       channel , scale , offset    , filter_len        , prio
    {   "temp"  , .cfg.analog   = { 0       , 0.1f  , -40.0f    , 8             }   , 2     },
    //  name    , .cfg.digital      pin , inverted  , debounce_ms                   , prio
    {   "lid"   , .cfg.digital  = { 7   , false     , 50                        }   , 4     },
    // clang-format on
};

/* 12b. ".mode" without a type labels every type without a header of its own;
 *      types with the same labels share item positions; a header for a type no
 *      row uses is aligned too. */
static const output_t outputs[] = {
    // clang-format off
    //  name    , .mode.blink                       on  , off       , prio
    //  name    , .mode.pulse                       on  , off       , prio
    //  name    , .mode.very_long_unused_type       x               , prio
    //  name    , .mode                             level           , prio
    {   "led"   , .mode.blink                   = { 100 , 900   }   , 1     },
    {   "horn"  , .mode.pulse                   = { 5   , 1000  }   , 2     },
    {   "fan"   , .mode.pwm                     = { 50          }   , 3     },
    // clang-format on
};

/* 12c. A union column in designated rows, next to a nested list;
 *      chained item designators and a blank line between rows. */
static const io_t ios[IO_MAX] = {
    // clang-format off
    //                      .cfg.digital        pin , .get.digital                              ,   range min   , max
    //                      .cfg.analog         channel , scale , .get.analog                   ,   range min   , max
    [IO_DOOR]           = { .cfg.digital    = { 3   , .get.digital  = door_get              }   , { 0           , 1     }   },

    [IO_TEMPERATURE]    = { .cfg.analog     = { 0       , 0.1f  , .get.analog   = temp_get  }   , { -40         , 125   }   },
    // clang-format on
};

/* 12d. A member with a single item: ".cfg.digital pin" still labels the union. */
static const pin_t pins[] = {
    // clang-format off
    //  name    , .cfg.digital      pin     , prio
    {   "door"  , .cfg.digital  = { 3   }   , 1     },
    {   "lid"   , .cfg.digital  = { 12  }   , 2     },
    // clang-format on
};

/* 12e. Blank lines may sit before and after header lines that repeat between rows. */
static const pin_t pins_spaced[] = {
    // clang-format off
    //  name    , .cfg.digital      pin     , prio
    {   "door"  , .cfg.digital  = { 3   }   , 1     },

    //  name    , .cfg.digital      pin     , prio

    {   "lid"   , .cfg.digital  = { 12  }   , 2     },
    // clang-format on
};

/* 12f. Items of a union member may be nested structs (".in_1 = { ... }"): one label
 *      per item, the first naming the struct; each is laid out like a braced row.
 *      Labels are compared without the spaces inside them. */
static const error_cfg_t errors[] = {
    // clang-format off
    //  name            , .cfg.single       get         , level                                                             , t_active
    {   "bool"          , .cfg.single   = { get_bool    , HIGH                                                          }   , 10        },
    //  name            , .cfg.logical      .in_1       get     , level     , .in_2     get     , level     , op            , t_active
    {   "logic"         , .cfg.logical  = { .in_1   = { get_a   , HIGH  }   , .in_2 = { get_b   , LOW   }   , OP_AND    }   , 20        },
    {   "logic_long"    , .cfg.logical  = { .in_1   = { get_c   , LOW   }   , .in_2 = { get_d   , HIGH  }   , OP_OR     }   , 30        },

    //  name            , .cfg.logical      .in_1       get     , level     , .in_2     get     , level     , op            , t_active
    {   "x"             , .cfg.logical  = { .in_1   = { x       , y     }   , .in_2 = { z       , w     }   , OP_OR     }   , 40        },
    // clang-format on
};

/* 12g. The first label of a nested struct may leave out its name; it then sits
 *      above the struct's first item. */
static const pair_cfg_t pairs[] = {
    // clang-format off
    //  name    , .cfg.pair             get     , level     , op
    {   "a"     , .cfg.pair = { .in = { get_a   , HIGH  }   , OP_AND    }   },
    // clang-format on
};

/* 13. Mechanical fixes (D34): blank lines before the first row and before "on" are
 *     removed. */
static const pin_t pins_a[] = {
    // clang-format off
    //  name    , pin
    {   "a"     , 1     },
    {   "bb"    , 22    },
    // clang-format on
};

/* 13a. A missing "," after "}" is added, an extra "," before "}" or at the end of the
 *      header is removed, and a block comment after a row becomes a line comment. */
static const pin_t pins_b[] = {
    // clang-format off
    //  name    , pin
    {   "a"     , 1     },  // first
    {   "bb"    , 22    },  // second
    {   "ccc"   , 333   },
    // clang-format on
};

/* 13b. A union column: a blank line between the header lines at the top is removed. */
static const io_cfg_t fixed_ios[] = {
    // clang-format off
    //  name    , .cfg.digital      pin         , prio
    //  name    , .cfg.analog       channel     , prio
    {   "door"  , .cfg.digital  = { 3       }   , 1     },
    {   "temp"  , .cfg.analog   = { 0       }   , 2     },
    // clang-format on
};

/* 14. Assignments (D43, D49): also compound operators and declarations; comment lines and
 *     blank lines between them do not split the region (D45). */
static void init_config(void)
{
    // clang-format off
    cfg.id                  = 0x123;                    // CAN id
    cfg.baudrate            |= 500000;                  /* bit/s */

    // the rest
    const uint32_t timeout  = (a == b) ? get(1, 2) : 3;
    // clang-format on
}

/* 14a. Defines, also with expressions and parameters; they start in the first
 *      column (D52). */
// clang-format off
#define CAN_ID          1               // foo
#define CAN_BAUDRATE    ((uint32_t)2)   // bar
#define CAN_OFFSET      (B - A)         // foobar
#define CAN_URL         "http://x"      /* text */
#define SQUARE(x)       ((x) * (x))
// clang-format on

/* 14b. An array of a plain type, and an enum; the last entry may lack its ",". */
static const uint16_t limits[][2] = {
    // clang-format off
    // rpm and deg C
    [SPEED][0]          = 8000, // rpm
    [TEMPERATURE][1]    = 125   // deg C
    // clang-format on
};
enum
{
    // clang-format off
    STATE_OFF       = 0,
    STATE_RUNNING   = 10,
    // clang-format on
};

/* 14c. Calls of one function, and X macros. */
static void init_pins(void)
{
    // clang-format off
    gpio_init(PORT_A    , 3         , OUTPUT    );  // LED
    gpio_init(PORT_B    , pin(1, 2) , INPUT     );  // button
    // clang-format on
    // clang-format off
    X(SPEED         , "a, b"    )
    X(TEMPERATURE   , "c"       )
    // clang-format on
}

/* 14d. One-line "if"s (D47). */
static void limit(void)
{
    // clang-format off
    if (a == b )            { c = d;                        }
    if (speed > SPEED_MAX)  { speed = SPEED_MAX; stop();    }   // limit
    if (!ready)             {                               }
    // clang-format on
}

/* 14e. Struct members (D54-D59): names on a tab stop, "*"s hanging before them, "*const"
 *      with the type; arrays, bitfields, attributes and macros in the type; every member
 *      has a /**< ... */ comment (D56). */
typedef struct
{
    // clang-format off
    uint32_t                            handle;                     /**< Handle */
    const motor_config_t               *config;                     /**< Configuration */
    const char *const                  *names;                      /**< Names */
    int *const                          p;                          /**< Constant pointer */
    char                              **pp;                         /**< Pointer to pointer */
    uint8_t                             buffer[BUFFER_SIZE];        /**< Buffer */
    uint32_t                            mode                : 3;    /**< Mode */
    [[deprecated]] volatile uint32_t    old;                        /**< Old value */
    PACKED(4) _Atomic(int)              count;                      /**< Count */
    // clang-format on
} motor_t;

/* 14f. Multi-line macros (D60-D63): each one's "\" on the tab stop after its widest line,
 *      the last line left out; the other lines form a line group of their own. */
// clang-format off
#define MOTOR_COUNT     2
#define MOTOR_INIT(m)                   \
    do {                                \
	(m)->speed = 0;                     \
        (m)->state = MOTOR_STATE_IDLE;  \
    } while (0)
#define MOTOR_MAX_SPEED 8000
// clang-format on
