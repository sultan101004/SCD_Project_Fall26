#!/usr/bin/env bash
set -euo pipefail

image_prefix=${1:-}
commit_tag=${2:-}
namespace="${SCD_KUBE_NAMESPACE:-idea-validator}"
render() {
    if [[ "$namespace" == idea-validator ]]; then
        kubectl kustomize k8s
    elif [[ "$namespace" == idea-completion ]]; then
        kubectl kustomize k8s | python3 -c '
import re, sys
for doc in sys.stdin.read().split("\n---\n"):
    if re.search(r"^kind: (Namespace|Ingress)$", doc, re.MULTILINE):
        continue
    rewritten, replacements = re.subn(
        r"^(  namespace: )idea-validator$", r"\1idea-completion", doc, flags=re.MULTILINE
    )
    if doc.strip() and replacements != 1:
        sys.exit("Unexpected resource scope; refusing to render shared-cluster staging YAML")
    if doc.strip():
        print(rewritten.rstrip(), end="\n---\n")
'
    else
        echo 'Unsupported app namespace.' >&2
        return 2
    fi
}
if [[ -z "$image_prefix" && -z "$commit_tag" ]]; then
    render
    exit
fi
if [[ ! "$image_prefix" =~ ^[a-z0-9][a-z0-9./:_-]+$ || ! "$commit_tag" =~ ^[0-9a-f]{40}$ ]]; then
    echo 'Use a container registry image prefix and a full Git SHA.' >&2
    exit 2
fi
render | sed -E "s|image: idea-validator-([a-z-]+):dev$|image: ${image_prefix}-\\1:${commit_tag}|"
