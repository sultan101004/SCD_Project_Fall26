#!/usr/bin/env bash
set -euo pipefail

namespace=${SCD_KUBE_NAMESPACE:-idea-validator}
image=${1:?Provide the deployed scout image}
job="retrieval-$(date +%s)-$$"
kubectl -n "$namespace" create --dry-run=client -f k8s/jobs/retrieval.yaml -o json |
    jq --arg job "$job" --arg image "$image" '.metadata.name = $job | .spec.template.spec.containers[0].image = $image' |
    kubectl -n "$namespace" create -f -
deadline=$((SECONDS + 140))
while ((SECONDS < deadline)); do
    conditions=$(kubectl -n "$namespace" get "job/$job" -o json)
    if jq -e '.status.conditions[]? | select(.type == "Complete" and .status == "True")' <<< "$conditions" >/dev/null; then
        kubectl -n "$namespace" logs "job/$job" --all-containers=true
        exit 0
    fi
    if jq -e '.status.conditions[]? | select(.type == "Failed" and .status == "True")' <<< "$conditions" >/dev/null; then
        break
    fi
    sleep 2
done
kubectl -n "$namespace" logs "job/$job" --all-containers=true
exit 1
