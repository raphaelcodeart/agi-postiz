# Reads single values from .env without executing it. Sourced by the db scripts.
#
# `source .env` runs the file as shell code, but .env follows Docker Compose's
# syntax, where `NAME=two words` is valid. In bash that line tries to run
# "words" and, under `set -e`, aborts the script: one such line silently stopped
# the weekly backup from 2026-09-20 to 2026-12-16.

# env_value NAME DEFAULT - the process environment wins, then .env, then DEFAULT.
env_value() {
  local name="$1" default="$2" value="${!1:-}"
  if [ -z "${value}" ] && [ -f .env ]; then
    value="$(sed -n "s/^${name}=//p" .env | tail -n 1 | tr -d '\r')"
    value="${value%\"}"; value="${value#\"}"
    value="${value%\'}"; value="${value#\'}"
  fi
  printf '%s' "${value:-${default}}"
}
