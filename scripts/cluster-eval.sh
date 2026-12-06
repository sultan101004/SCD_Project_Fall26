#!/usr/bin/env bash
set -euo pipefail

namespace=idea-validator
image=${1:?Provide the deployed scout image}
job="retrieval-$(date +%s)-$$"
kubectl -n "$namespace" create --dry-run=client -f k8s/jobs/retrieval.yaml -o json |
    jq --arg job "$job" --arg image "$image" '.metadata.name = $job | .spec.template.spec.containers[0].image = $image' |
    kubectl -n "$namespace" create -f -
if ! kubectl -n "$namespace" wait --for=condition=complete --timeout=140s "job/$job"; then
    kubectl -n "$namespace" logs "job/$job" --all-containers=true
    exit 1
fi
kubectl -n "$namespace" logs "job/$job" --all-containers=true
