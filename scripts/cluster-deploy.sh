#!/usr/bin/env bash
set -euo pipefail

image_prefix=$1
commit_tag=$2
namespace="${SCD_KUBE_NAMESPACE:-idea-validator}"
[[ "$namespace" == idea-validator || "$namespace" == idea-completion ]] || exit 2
deployments=(gateway orchestrator profiles knowledge niches ideation critic tools verdict)
manifest=$(mktemp)
declare -A previous_images=()
scd_forwarder=
cleanup() {
    if [[ -n "$scd_forwarder" ]]; then
        kill "$scd_forwarder" 2>/dev/null || true
        wait "$scd_forwarder" 2>/dev/null || true
    fi
    rm -f "$manifest"
}
trap cleanup EXIT
scripts/render-cluster.sh "$image_prefix" "$commit_tag" > "$manifest"
scripts/cluster-secrets.sh
for component in "${deployments[@]}"; do
    previous_images[$component]=$(kubectl -n "$namespace" get "deployment/$component" --ignore-not-found         -o jsonpath='{.spec.template.spec.containers[0].image}')
done
scout_image=$(kubectl -n "$namespace" get cronjob/scout --ignore-not-found     -o jsonpath='{.spec.jobTemplate.spec.template.spec.containers[0].image}')
rollback() {
    trap - ERR
    for component in "${deployments[@]}"; do
        if [[ -n "${previous_images[$component]:-}" ]]; then
            kubectl -n "$namespace" set image "deployment/$component" "$component=${previous_images[$component]}" || true
        else
            kubectl -n "$namespace" scale "deployment/$component" --replicas=0 || true
        fi
    done
    if [[ -n "$scout_image" ]]; then
        kubectl -n "$namespace" set image cronjob/scout "scout=$scout_image" || true
    else
        kubectl -n "$namespace" patch cronjob/scout --type=merge -p '{"spec":{"suspend":true}}' || true
    fi
}
trap rollback ERR
kubectl apply -f "$manifest"
for component in "${deployments[@]}"; do
    kubectl -n "$namespace" rollout status "deployment/$component" --timeout=180s
done
job="snapshot-$(date +%s)-$$"
kubectl -n "$namespace" create job "$job" --from=cronjob/scout --dry-run=client -o json |
    jq '.spec.template.spec.containers[0].args = ["--from-snapshot", "/app/data/cards-snapshot.jsonl"] | .spec.ttlSecondsAfterFinished = 3600' |
    kubectl -n "$namespace" create -f -
kubectl -n "$namespace" wait --for=condition=complete --timeout=120s "job/$job"

gateway_port=18094
kubectl -n "$namespace" port-forward --address=127.0.0.1 svc/gateway "$gateway_port:8000" >/dev/null 2>&1 &
scd_forwarder=$!
for _ in {1..25}; do
    kill -0 "$scd_forwarder"
    if curl -fsS "http://127.0.0.1:$gateway_port/ready" >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
python3 .github/scripts/smoke_validate.py "http://127.0.0.1:$gateway_port"
trap - ERR
