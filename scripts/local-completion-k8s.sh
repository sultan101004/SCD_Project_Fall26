#!/usr/bin/env bash
# Build and deploy the current local completion tree, never the submitted-demo cluster.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
profile=scd-completion
namespace=idea-validator
port="${SCD_COMPLETION_PORT:-8082}"
if [[ ${1:-} == --shared-profile ]]; then
    profile=scd-test
    namespace=idea-completion
    shift
fi

if [[ ${1:-} == --forward ]]; then
    exec kubectl --context "$profile" -n "$namespace" port-forward --address=127.0.0.1 svc/gateway "$port:8000"
fi
[[ $# -eq 0 ]] || { echo "Usage: $0 [--shared-profile] [--forward]" >&2; exit 2; }
for binary in docker minikube kubectl jq python3; do command -v "$binary" >/dev/null; done
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
# Dirty work is versioned by a digest of exactly this tree, not passed off as a Git commit SHA.
if [[ -z "$(git status --porcelain)" ]]; then
    tree_tag=$(git rev-parse HEAD)
    echo "Building committed revision $tree_tag"
else
    tree_tag=$(python3 - <<'PY'
import hashlib, os, subprocess
from pathlib import Path
names = subprocess.check_output(["git", "ls-files", "-z", "-c", "-o", "--exclude-standard"]).split(b"\0")
digest = hashlib.sha256()
for name in sorted(set(names) - {b""}):
    file = Path(os.fsdecode(name))
    if not file.is_file() or file.is_symlink():
        continue
    digest.update(len(name).to_bytes(4, "big") + name + hashlib.sha256(file.read_bytes()).digest())
print(digest.hexdigest()[:40])
PY
)
    echo "Building local worktree digest $tree_tag"
fi
docker compose --profile '*' config --format json |
    jq -e --arg tag "$tree_tag" '{services: (.services | to_entries | map(select(.value.build != null)) |
        map({key, value: {image: (.value.image | sub(":dev$"; ":" + $tag))}}) | from_entries)}' > "$temp/compose.yaml"
docker compose -f docker-compose.yml -f "$temp/compose.yaml" --profile '*' build

if [[ "$profile" == scd-completion ]]; then
    minikube start -p "$profile" --driver=docker --cni=calico --memory=2200 --cpus=2 --keep-context
else
    [[ "$namespace" == idea-completion ]]
    kubectl --context "$profile" --request-timeout=10s -n idea-validator get deploy/gateway >/dev/null
fi
mapfile -t images < <(jq -r '.services[].image' "$temp/compose.yaml")
[[ ${#images[@]} -gt 0 ]]
for image in "${images[@]}"; do
    [[ "$image" == idea-validator-*:"$tree_tag" ]] || { echo "Unexpected image: $image" >&2; exit 1; }
done
docker save "${images[@]}" | docker exec -i "$profile" docker load
# Isolate child deployment commands from the laptop's default kubectl context.
kubectl --context "$profile" config view --minify --flatten --raw > "$temp/kubeconfig"
export KUBECONFIG="$temp/kubeconfig" SCD_KUBE_NAMESPACE="$namespace"
[[ "$(kubectl config current-context)" == "$profile" ]]
bash scripts/cluster-deploy.sh idea-validator "$tree_tag"
kubectl -n "$namespace" get deployments,pods
mode=""
if [[ "$profile" == scd-test ]]; then mode="--shared-profile "; fi
printf '\nOpen a second terminal and run: bash scripts/local-completion-k8s.sh %s--forward\nThen open http://127.0.0.1:%s/\n' "$mode" "$port"
