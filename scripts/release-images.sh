#!/usr/bin/env bash
set -euo pipefail

image_prefix=$1
commit_tag=$2
service_images=$(docker compose --profile '*' config --format json | jq -er '
  .services | to_entries[] | select(.value.build) | [.key, .value.image] | @tsv
')
while IFS=$'\t' read -r service image; do
    release_image="$image_prefix-$service:$commit_tag"
    docker tag "$image" "$release_image"
    docker push "$release_image"
done <<< "$service_images"
