#!/usr/bin/env bash
# Open Invisible Friend on macOS with a double click: Finder only runs .command files.
exec bash "$(dirname "${BASH_SOURCE[0]}")/run.sh"
