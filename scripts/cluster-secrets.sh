#!/usr/bin/env bash
set -euo pipefail

namespace="${SCD_KUBE_NAMESPACE:-idea-validator}"
[[ "$namespace" == idea-validator || "$namespace" == idea-completion ]] || exit 2
kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f -
if kubectl -n "$namespace" get secret idea-runtime --ignore-not-found -o name | grep -q .; then
    exit 0
fi
profile_password=$(openssl rand -hex 24)
evidence_password=$(openssl rand -hex 24)
{
    printf 'profile-password=%s\n' "$profile_password"
    printf 'evidence-password=%s\n' "$evidence_password"
    printf 'profile-url=postgresql://idea_validator:%s@profile-db:5432/idea_validator\n' "$profile_password"
    printf 'evidence-url=postgresql://idea_evidence:%s@knowledge-db:5432/idea_evidence\n' "$evidence_password"
    if [[ -n "${PRODUCT_HUNT_TOKEN:-}" ]]; then
        printf 'product-hunt-token=%s\n' "$PRODUCT_HUNT_TOKEN"
    fi
} | kubectl -n "$namespace" create secret generic idea-runtime --from-env-file=/dev/stdin
