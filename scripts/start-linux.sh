#!/bin/sh
# Resolve the package relative to this file, even from a desktop shortcut.
set -eu
CDPATH='' cd "$(dirname "$0")/.."
for interpreter in python3 python; do
    if "$interpreter" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        exec "$interpreter" -X utf8 -m agentdeck --open "$@"
    fi
done
printf '%s\n' '请先安装 Python 3.10 或更高版本，并确认终端能找到 python3。' >&2
exit 1
