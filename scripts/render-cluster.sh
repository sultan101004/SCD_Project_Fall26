#!/usr/bin/env bash
set -euo pipefail

image_prefix=${1:-}
commit_tag=${2:-}
if [[ -z "$image_prefix" && -z "$commit_tag" ]]; then
    kubectl kustomize k8s
    exit
fi
if [[ ! "$image_prefix" =~ ^[a-z0-9][a-z0-9./:_-]+$ || ! "$commit_tag" =~ ^[0-9a-f]{40}$ ]]; then
    echo 'Use a container registry image prefix and a full Git SHA.' >&2
    exit 2
fi
kubectl kustomize k8s | sed -E "s|image: idea-validator-([a-z-]+):dev$|image: ${image_prefix}-\\1:${commit_tag}|"
