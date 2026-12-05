#!/usr/bin/env bash
# Retake the README screenshots of the Installed and Install tabs (made-up mods, Debian 13 container, offscreen Qt).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
IMAGE="spt-ui-test:debian13"
podman image exists "$IMAGE" || podman build -q -t "$IMAGE" -f "$HERE/Containerfile" "$HERE"
mkdir -p "$ROOT/docs/screenshots"
exec podman run --rm --network=none -v "$ROOT":/repo:ro -v "$ROOT/docs/screenshots":/out -v "$HERE/readme_shots.py":/h/readme_shots.py:ro \
  "$IMAGE" /v/bin/python /h/readme_shots.py
