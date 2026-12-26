#!/bin/bash
# Double-click this file on a Mac to start Pollen LaunchLab.

stay_open() {
  echo
  read -r -p "Press Return to close this window. " _
  exit 1
}

cd "$(dirname "$0")" || { echo "The app's folder could not be opened."; stay_open; }
if [ ! -f start.py ]; then
  echo "This file must stay in the Pollen LaunchLab folder, next to start.py and app.py."
  stay_open
fi

suits() { "$1" -c 'import sys, venv; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 15))' >/dev/null 2>&1; }

find_python() {
  local folder version candidate
  for version in 3.15 3.14 3.13 3.12; do
    for candidate in "/Library/Frameworks/Python.framework/Versions/$version/bin/python$version" \
                     "/opt/homebrew/bin/python$version" "/usr/local/bin/python$version" "$(command -v "python$version")"; do
      if [ -x "$candidate" ] && suits "$candidate"; then echo "$candidate"; return; fi
    done
  done
  candidate="$(command -v python3)"
  # Apple's own /usr/bin/python3 only offers to install developer tools, so it is skipped.
  if [ -n "$candidate" ] && [ "$candidate" != "/usr/bin/python3" ] && suits "$candidate"; then echo "$candidate"; fi
}

python="$(find_python)"
if [ -z "$python" ]; then
  cat <<'TEXT'
Pollen LaunchLab needs Python, a free program. A version from 3.12 to 3.15 was not found on this Mac.

  1. Open this page in your browser:  https://www.python.org/downloads/macos/
  2. Download the "macOS 64-bit universal2 installer" for Python 3.15 (3.12 or newer also works).
  3. Open the downloaded file and follow the steps.
  4. Double-click "Start Pollen LaunchLab" again.
TEXT
  stay_open
fi

"$python" start.py || stay_open
