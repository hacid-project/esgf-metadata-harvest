"""Harvest of ESGF dataset and file metadata (see README.md)."""

import re

# Version of the format of the files written (records kept, summaries, ledger records, file names). Raised when a
# field is removed or changes meaning, or the layout changes; adding a field does not raise it. Changes are listed in
# harvester/release_readme.md (section "Format").
FORMAT = 1

# A release is named after the date of its last harvest, with a suffix for a re-release of the same date.
RELEASE_VERSION = re.compile(r"^\d{4}-\d{2}-\d{2}(\.[1-9]\d*)?$")
