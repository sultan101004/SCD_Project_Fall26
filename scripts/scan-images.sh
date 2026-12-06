#!/usr/bin/env bash
set -euo pipefail

scanner="${TRIVY_IMAGE:-ghcr.io/aquasecurity/trivy:0.77.0}"
cache="${TRIVY_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/idea-validator-trivy}"
mkdir -p "$cache"
docker run --rm -v "$cache:/root/.cache/trivy" "$scanner" image --download-db-only --timeout 12m --no-progress
images=$(docker compose --profile '*' config --format json |
    jq -er '.services | to_entries[] | select(.value.build) | .value.image')
failed=0
while IFS= read -r image; do
    if ! docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
        -v "$cache:/root/.cache/trivy" "$scanner" image --image-src docker --scanners vuln \
        --severity CRITICAL --ignore-unfixed --skip-db-update --no-progress --timeout 5m --exit-code 1 "$image"; then
        failed=1
    fi
done <<< "$images"
exit "$failed"
