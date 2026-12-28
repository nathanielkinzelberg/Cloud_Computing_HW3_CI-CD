#!/usr/bin/env bash
# Prints the lines of log.txt in the format the assignment requires.
#
#   log.sh start <time> <names>          lines 1-2
#   log.sh images register=0 ...         line 3   (0 = built)
#   log.sh containers register=0 ...     line 4   (0 = running)
#   log.sh pytests 0                     line 5   (0 = all passed)
set -euo pipefail

# print_line <format when 0> <format otherwise> name=status...
print_line() {
  local ok=$1 bad=$2 sep="" pair format
  shift 2
  for pair in "$@"; do
    if [ "${pair#*=}" = 0 ]; then format=$ok; else format=$bad; fi
    printf "%s$format" "$sep" "${pair%%=*}"
    sep=" "
  done
  echo
}

command=${1:-}
shift || true

case "$command" in
  start)      printf '%s\n%s\n' "$1" "$2" ;;
  images)     print_line "image %s successfully built;" "image %s not able to be built;" "$@" ;;
  containers) print_line "Container %s up and running;" "Container %s failed to run;" "$@" ;;
  pytests)    if [ "$1" = 0 ]; then echo "All pytests succeeded;"; else echo "pytests failed;"; fi ;;
  *)          echo "unknown command: $command" >&2; exit 2 ;;
esac
