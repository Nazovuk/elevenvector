"""Finite work bounds, not provider-schema maxima (M14.5).

Retained Highlightly responses contain up to 40 entries/team. Allow headroom
without changing the 16 KiB decoded transport cap or scheduler admission limits.
One two-team fixture is published atomically, including unmapped raw labels.
"""

MAX_STATISTICS_PER_TEAM = 64
MAX_UNPUBLISHED_STATISTICS_ROWS = 2 * MAX_STATISTICS_PER_TEAM
