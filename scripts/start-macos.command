#!/bin/sh
# Finder can start a .command file without setting the working directory.
set -eu
CDPATH='' cd "$(dirname "$0")/.."
# Finder may not inherit Homebrew's PATH from the interactive shell.
for interpreter in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 python; do
    if "$interpreter" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        exec "$interpreter" -X utf8 -m agentdeck --open "$@"
    fi
done
printf '%s\n' '请先安装 Python 3.10 或更高版本，再打开此文件。' >&2
exit 1
