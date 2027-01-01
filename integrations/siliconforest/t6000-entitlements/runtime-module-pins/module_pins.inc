// SPDX-License-Identifier: MIT
// Included after the runtime in the lab copy of XNU kern_trustcache.c, and by test.c.
#include "sf_module_pins.h"

_Static_assert(SF_MODULE_PINS_SEQUENCE >= SF_MODULE_PINS_FLOOR, "manifest rolled back");

#if SF_MODULE_PINS_TEST
/* Never defined. A kernel holding synthetic pins must fail to link. */
extern const char sf_test_module_pins_must_not_link;
__attribute__((used)) static const void *const sf_module_pins_test_marker =
    &sf_test_module_pins_must_not_link;
#endif

#if SF_MODULE_PINS_COUNT
_Static_assert(SF_MODULE_PINS_FLOOR >= 1, "pins without a rollback floor");
_Static_assert(sizeof sf_module_pin_table / sizeof sf_module_pin_table[0] ==
    SF_MODULE_PINS_COUNT && SF_MODULE_PINS_COUNT <= SF_TC_MAX_MODULES, "pin count");
static const struct sf_module_pins sf_module_pin_list = {
	sf_module_pin_table, SF_MODULE_PINS_COUNT
};
#endif

/* Constant data from a manifest authenticated at build time. This takes no
 * input, so nothing in the module, device tree or root image can affect it. */
const struct sf_module_pins *
sf_trusted_module_pins(void)
{
#if SF_MODULE_PINS_COUNT
	return &sf_module_pin_list;
#else
	return NULL;
#endif
}
