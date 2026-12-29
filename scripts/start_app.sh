#!/usr/bin/env bash
# Starts the app from images that already exist and waits until it is usable.
#
# Prints one "name=0" (running) or "name=1" (failed) per container, in the order
# log.txt needs. Exits with 1 if any container failed.
set -uo pipefail

TIMEOUT=90

# container_up <service> [host port]
# A service counts as up when it answers HTTP, a MongoDB when it is healthy.
container_up() {
  local service=$1 port=${2:-} id status deadline=$((SECONDS + TIMEOUT))
  while [ "$SECONDS" -lt "$deadline" ]; do
    id=$(docker compose ps -a -q "$service")
    [ -n "$id" ] || return 1
    status=$(docker inspect -f '{{.State.Status}}' "$id")
    [ "$status" = running ] || return 1
    if [ -n "$port" ]; then
      curl -s -o /dev/null --max-time 5 "http://localhost:$port/" && return 0
    else
      [ "$(docker inspect -f '{{.State.Health.Status}}' "$id")" = healthy ] && return 0
    fi
    sleep 1
  done
  return 1
}

# One at a time: with a single "up", one failing MongoDB would also stop the
# services that do not use it from starting. An error here shows up below as a
# container that is not running.
for service in register trainer schedule; do
  docker compose up -d --no-build "$service" >&2
done

failed=0
check() {
  if container_up "$@"; then echo "$1=0"; else echo "$1=1"; failed=1; fi
}

check register 5001
check trainer 5002
check schedule 5003
check mongo-registry
check mongo-exercises
exit $failed
