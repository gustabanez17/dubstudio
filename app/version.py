"""App version. release.ps1 bumps VERSION; the GitHub release workflow checks it matches the tag.

MIN_RUNTIME: raise it (and RUNTIME in dubstudio.py, then rebuild the .exe) only when an update needs a new
library or a change in dubstudio.py. Updates with a higher MIN_RUNTIME than the installed .exe are refused
and the app points her to the new installer instead.
"""
VERSION = "1.0.10"
MIN_RUNTIME = 1
REPO = "gustabanez17/dubstudio"  # GitHub owner/name where releases are published
