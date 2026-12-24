"""
Design tokens: the one place for sizes, spacing, type and timing.

Colours are per theme and live in ``faraday/themes.py``; ``theme.current()``
returns them ready to use.
"""

SPACE = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24, "xxl": 32}
RADIUS = {"chip": 4, "sm": 6, "row": 8, "md": 10, "lg": 12}

# Type scale in pixels at 100% text size.
TYPE = {"display": 26, "title": 24, "page": 20, "code": 22, "heading": 15, "value": 14, "base": 13, "small": 12,
        "tiny": 11}
FONT_FAMILIES = ("IBM Plex Sans", "Segoe UI Variable", "Segoe UI")
MONO_FAMILIES = ("IBM Plex Mono", "Cascadia Mono", "Consolas")

TITLE_BAR = 44
SIDEBAR = 212
LIST_PANE = 372
LIST_PANE_MIN = 268
PAGE = 1000           # the widest a page gets; every page title starts at its left edge
NAV_ROW = 32
LIST_ROW = 56        # a 54 px row with a 2 px gap
FIELD_ROW = 48
CONTROL = 32

# Milliseconds. Motion only ever confirms something the user did.
MOTION = {"fast": 110, "base": 160}
