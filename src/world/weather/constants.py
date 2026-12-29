"""Constants for the weather system (#1522)."""

from world.game_clock.constants import Season

# Prefix for the ``source`` tag on weather-written ``LocationValueModifier`` rows, so a region's
# transient weather exposure can be cleared/rewritten on each roll. Full tag: ``weather:<area_pk>``.
WEATHER_SOURCE_PREFIX = "weather:"

# How many days a weather exposure takes to fully fade if never refreshed — the per-row
# ``change_per_day`` is derived as ``round(-value / WEATHER_FADE_DAYS)`` so weather softens between
# rolls and self-clears if the cron stalls. PLACEHOLDER (real cadence is a tuning pass).
WEATHER_FADE_DAYS = 1.0

# Global per-month temperature shift applied on top of every region's flat climate
# baseline (#1522). The IC clock's month (``game_clock`` → ``get_ic_now().month``)
# indexes this curve; the value is *added* to a climate's signed ``temperature`` before
# it decomposes onto the COLD/HEAT exposure axes. A smooth build-and-lower curve:
# coldest in deep winter (Jan), hottest in high summer (Jul), crossing neutral in the
# shoulder months. Because the shift is global and the baseline is per-region, a
# temperate region crosses into real COLD in winter while a tropical region's high
# baseline keeps it warm year-round ("no real winter") for free.
#
# PLACEHOLDER magnitudes — the *shape* matches the design; the numbers are a later
# author-tuning pass (grep PLACEHOLDER). Moisture has no monthly curve: its seasonal
# variation rides on the weather layer (rain-type weather is season-gated), not here.
MONTH_TEMPERATURE_SHIFT: dict[int, int] = {
    1: -50,  # January — coldest
    2: -35,  # February — very cold
    3: -15,  # March — cool
    4: 5,  # April — warming
    5: 20,  # May — warmer
    6: 35,  # June — hot
    7: 45,  # July — hottest
    8: 35,  # August — hot
    9: 15,  # September — less warm
    10: 0,  # October — neutral
    11: -15,  # November — cooler
    12: -35,  # December — very cold
}

# The month whose shift an area held in a season has all year (#6056): the season's middle one.
HELD_SEASON_MONTH: dict[Season, int] = {
    Season.SPRING: 4,
    Season.SUMMER: 7,
    Season.AUTUMN: 10,
    Season.WINTER: 1,
}
