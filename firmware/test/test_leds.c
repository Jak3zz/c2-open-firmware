/* test_leds.c: what the LED chain shows while connected: Home, the grips and
 * the dock, from the mode, the host and the LED settings (core/gp_leds.c). */
#include <string.h>
#include "test.h"
#include "gamepad.h"
#include "gp_leds.h"
#include "gp_settings.h"

/* The C2's chain (boards/c2/gamepad_c2.c). */
const struct gp_board_info gp_board_info = {
    .leds = { .count = 8, .home = 0, .player = { 1, 2, 3, 4 }, .grip = { 5, 6 }, .dock = 7 },
};
enum { HOME = 0, LEFT = 5, RIGHT = 6, DOCK = 7 };

static u8 frame[GP_LEDS_MAX][3];
static int frames;
void gp_board_led_send(const u8 (*rgb)[3], int n)
{
    memcpy(frame, rgb, n * 3);
    frames++;
}

#define CHECK_RGB(slot, r, g, b) do { \
    CHECK_EQ(frame[slot][0], r); CHECK_EQ(frame[slot][1], g); CHECK_EQ(frame[slot][2], b); \
} while (0)

static const u8 yellow[3] = { 16, 9, 0 };       /* gp_core.c: Steam mode */

/* Each test: defaults, Steam's colour, no host colour yet. */
static void fresh(void)
{
    gp_settings_set_defaults(1);
    gp_leds_set_mode_colour(yellow);
    gp_leds_host_gone();
}

static void defaults_as_before_the_settings(void)
{
    static const u8 steam[3] = { 200, 0, 100 };
    fresh();
    CHECK_RGB(HOME, 15, 9, 0);                           /* the mode's, 6 %: stock's level, 16 -> 15 */
    CHECK_RGB(LEFT, 15, 9, 0);                           /* Home's until the host sends one */
    CHECK_RGB(RIGHT, 15, 9, 0);
    CHECK_RGB(DOCK, 15, 9, 0);
    gp_leds_set_host_rgb(steam);
    CHECK_RGB(HOME, 200, 0, 100);                        /* the host's, as sent */
    CHECK_RGB(LEFT, 200, 0, 100);
    CHECK_RGB(RIGHT, 200, 0, 100);
    CHECK_RGB(DOCK, 200, 0, 100);
    gp_leds_host_gone();                                 /* the next host's, not this one's */
    CHECK_RGB(HOME, 15, 9, 0);
    CHECK_RGB(LEFT, 15, 9, 0);
}

static void home_in_the_mode_colour_grips_from_the_host_only(void)
{
    static const u8 steam[3] = { 200, 0, 100 };
    fresh();
    gp_settings.home_led_source = GP_HOME_MODE;
    gp_settings.grip_leds_host_only = 1;
    gp_leds_update();
    CHECK_RGB(HOME, 15, 9, 0);
    CHECK_RGB(LEFT, 0, 0, 0);                            /* dark until the host */
    CHECK_RGB(RIGHT, 0, 0, 0);
    CHECK_RGB(DOCK, 0, 0, 0);
    gp_leds_set_host_rgb(steam);
    CHECK_RGB(HOME, 15, 9, 0);                           /* the mode's still */
    CHECK_RGB(LEFT, 200, 0, 100);
    CHECK_RGB(RIGHT, 200, 0, 100);
    gp_leds_host_gone();
    CHECK_RGB(LEFT, 0, 0, 0);
}

static void home_level(void)
{
    static const u8 steam[3] = { 200, 100, 0 };
    fresh();
    gp_settings.home_led_level = 100;
    gp_leds_update();
    CHECK_RGB(HOME, 255, 144, 0);                        /* 16 * 16 = 256: clipped */
    gp_settings.home_led_level = 0;
    gp_leds_update();
    CHECK_RGB(HOME, 0, 0, 0);
    gp_leds_set_host_rgb(steam);
    CHECK_RGB(HOME, 200, 100, 0);                        /* the host's: as sent, not the level */
}

static void grips_own_colours(void)
{
    static const u8 steam[3] = { 200, 100, 0 };
    fresh();
    gp_settings.grip_led_override = 1;
    memcpy(gp_settings.grip_rgb[0], (u8[]){ 1, 2, 3 }, 3);
    memcpy(gp_settings.grip_rgb[1], (u8[]){ 4, 5, 6 }, 3);
    gp_leds_update();
    CHECK_RGB(LEFT, 1, 2, 3);
    CHECK_RGB(RIGHT, 4, 5, 6);
    CHECK_RGB(DOCK, 1, 2, 3);                            /* the dock follows the left grip */
    gp_leds_set_host_rgb(steam);                         /* the host's doesn't change them */
    CHECK_RGB(LEFT, 1, 2, 3);
    CHECK_RGB(RIGHT, 4, 5, 6);
    CHECK_RGB(HOME, 200, 100, 0);                        /* Home still the host's */
}

static void per_led_respects_the_settings(void)
{
    u8 c[GP_LEDS_MAX][3];
    for (int i = 0; i < GP_LEDS_MAX; i++) {
        c[i][0] = 100 + i, c[i][1] = 0, c[i][2] = 50;
    }
    fresh();
    gp_leds_set_per_led(&c[0][0], 0);                    /* defaults: everywhere, as before */
    CHECK_RGB(HOME, 100, 0, 50);
    CHECK_RGB(LEFT, 105, 0, 50);
    CHECK_RGB(RIGHT, 106, 0, 50);

    gp_settings.home_led_source = GP_HOME_MODE;
    gp_settings.grip_led_override = 1;
    memcpy(gp_settings.grip_rgb[0], (u8[]){ 1, 2, 3 }, 3);
    gp_leds_set_per_led(&c[0][0], 0);
    CHECK_RGB(HOME, 15, 9, 0);                           /* the mode's */
    CHECK_RGB(LEFT, 1, 2, 3);                            /* own colours win */
}

static void low_battery_over_home(void)
{
    static const u8 red[3] = { 40, 0, 0 };
    fresh();
    gp_leds_set_lowbat_rgb(red);
    gp_leds_low_battery(1, 1);                           /* lit at once: the flash's phase starts */
    CHECK_RGB(HOME, 40, 0, 0);
    gp_leds_low_battery(0, 1);
    CHECK_RGB(HOME, 15, 9, 0);
}

int main(void)
{
    RUN(defaults_as_before_the_settings);
    RUN(home_in_the_mode_colour_grips_from_the_host_only);
    RUN(home_level);
    RUN(grips_own_colours);
    RUN(per_led_respects_the_settings);
    RUN(low_battery_over_home);
    return t_done("test_leds");
}
