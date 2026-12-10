# Section E verification and runbook

The completion workspace contains 384 training requests from 64 ideas and 72 held-out requests from 12 ideas. It contains **3 valid Groq training judgments, 3 held-out Groq drafts, and zero recorded human checks**. The requests are structurally valid, with no overlap in idea IDs or evidence card IDs. The original files and hashes are listed in [dataset-audit.json](dataset-audit.json). The export and merge commands correctly reject these inputs. [Verification output](verification.txt)

## Rubric status

| Item | Status | Missing evidence or input |
|---|---|---|
| 300 valid training examples and 60 hand checks | Blocked | 297 additional valid labels at the time of the audit. Sixty genuine training checks can count toward that total. |
| Reproducible LoRA implementation | Prepared and checked | The full run needs an eligible dataset and CUDA. Commands and pinned settings are ready. |
| Fine-tuned 1B–3B container used by a scorer | Blocked | Merged weights, adapter, training settings, and an isolated Kubernetes demo with capacity for inference. Manifest client dry run passed. |
| Free hosted fallback with local model unavailable | Blocked | A running tuned-model demo and a valid key from an explicitly verified Groq Free workspace. |
| Base, tuned and hosted comparison | Blocked | At least 60 human-labelled held-out rows, three working endpoints, and the exact training export. |
| Real case where tuning did not help | Blocked | A measured case from the comparison. There are no comparison results yet. |

## Review and export

Each reviewer has a separate 36-row packet and can choose thirty or more rows. Each packet contains six distinct ideas with all six scoring dimensions. There are separate packets for training verification and held-out evaluation. Scores are blank and model drafts are hidden. Use your real reviewer name when recording a real decision.

In the completion workspace with the project Python dependencies installed:

```sh
python -m training.section_e audit
python -m training.review output/section-e/training-review/student.jsonl --split train --reviewer "YOUR NAME" --limit 30 --blind
python -m training.review output/section-e/training-review/ammar.jsonl --split train --reviewer "Ammar" --limit 30 --blind
python -m training.review output/section-e/review/student.jsonl --reviewer "YOUR NAME" --limit 30 --blind
python -m training.review output/section-e/review/ammar.jsonl --reviewer "Ammar" --limit 30 --blind
```

## Draft training labels with provenance

The re-audit found **381 null judgments, 3 valid Groq judgments, and zero invalid saved judgments**. The three example gaps in [draft-audit.json](draft-audit.json) have no score to repair.

Use the hosted labeller only with a verified Groq Free workspace. The optional copy below preserves prior judgments if they exist. The labeller resumes on blanks. Treat its output as drafts. The separate validation command checks exact request identity, schema, half-point scores, citations, and model identity. It records the original file hash, draft batch hash, model and validation timestamp without writing any human-review fields. It leaves missing or rejected rows blank.

```sh
if test -f training/data/train-labelled.jsonl; then
  cp -n training/data/train-labelled.jsonl training/data/train-drafts-labelled.jsonl
fi
SCORER_HOSTED_POLICY=groq-free-confirmed python -m training.labels label \
  training/data/train.jsonl training/data/train-drafts-labelled.jsonl --limit 30 --prompt-groq-key
python -m training.drafts audit training/data/train-drafts-labelled.jsonl
python -m training.drafts validate training/data/train-drafts-labelled.jsonl \
  --output training/data/train-validated-labelled.jsonl
```

Repeat the label command for the remaining blanks and use a fresh validated output filename for a new validation batch. Set the validated batch as the machine-label input to the human merge by moving it to `training/data/train-labelled.jsonl` after keeping a copy of the previous file. Once both people have finished their reviews:

```sh
python -m training.section_e merge --split train
python -m training.section_e merge --split review
python -m training.section_e audit
python -m training.labels export-train training/data/train-human.jsonl training/data/train-messages.jsonl
python -m training.labels export-review training/data/review-human.jsonl training/data/review-messages.jsonl
```

Keep the held-out JSONL and messages out of training and hyperparameter selection.

## Full run on CUDA

Use a CUDA-enabled Python environment with the pinned [training dependencies](../../training/requirements.txt). Select a fresh output directory. The trainer saves the adapter, merged weights, GPU and precision, settings, grouped split counts and SHA-256 of the exact input. It uses rank 8 on `q_proj`/`v_proj`, alpha 16, dropout 0.05, learning rate 0.0002, seed 42, gradient accumulation 8 and BF16 or FP16. This is LoRA with no weight quantization.

```sh
python -m pip install -r training/requirements.txt
python -c 'import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_name())'
python -m training.train training/data/train-messages.jsonl training/output/section-e-full \
  --revision 989aa7980e4cf806f80c7fef2b1adb7bc71aa306 --epochs 2
python -m training.checkpoint training/data/train-messages.jsonl training/output/section-e-full \
  > output/section-e/checkpoint-manifest.json
```

## Kubernetes inference and fallback

Run only on an isolated, provisioned completion cluster. Its pods need enough memory for the CPU model container and sufficient speed to complete before the scorer timeout. Load the verified image into the dedicated profile and apply the opt-in manifest there. Keep GHCR publication and the submitted stack out of this procedure.

```sh
docker build -t rubric-model-server:local -f training/model-server/Dockerfile training/model-server
docker build -t rubric-tuned-model:completion -f training/model-server/Dockerfile.tuned \
  --build-context checkpoint=training/output/section-e-full training/model-server
minikube -p scd-completion image load rubric-tuned-model:completion
docker image inspect rubric-tuned-model:completion --format '{{.Id}}' > output/section-e/image-id.txt
k() { kubectl --context scd-completion -n idea-validator "$@"; }
k apply -f training/model-server/kubernetes.yaml
k rollout status deployment/model-worker --timeout=10m
k set env deployment/scorer LOCAL_SCORER_URL=http://model-worker:8000 LOCAL_SCORER_MODEL=local-qwen-lora
k scale deployment/scorer --replicas=1
k set env deployment/orchestrator SCORER_URL=http://scorer:8000 SCORER_MAX_CALLS=1
k rollout status deployment/scorer
k rollout status deployment/orchestrator
k get deployment model-worker -o wide > output/section-e/model-deployment.txt
k get pods -l app=model-worker -o jsonpath='{.items[0].status.containerStatuses[0].imageID}' >> output/section-e/image-id.txt
```

Keep a port forward running in another terminal with `kubectl --context scd-completion -n idea-validator port-forward --address 127.0.0.1 svc/scorer 8102:8000`. Verify the tuned response with:

```sh
python -m training.verify_score training/data/review-human.jsonl output/section-e/tuned-score.json \
  --url http://127.0.0.1:8102 --model local-qwen-lora
```

In the demo app, approve one model call on an idea with public evidence. Save the resulting verdict and trace. The blend may affect dimension scores; the rules engine still computes the final verdict.

For the fallback check, verify the Free plan. In the dedicated namespace, populate only the Groq key, policy and relay token fields in the existing runtime Secret. The manifests give the Groq key to Tools and the relay token to Tools and the scorer. The following passes secrets over standard input without printing them.

```sh
set +x
read -rsp 'Verified Groq Free key: ' GROQ_API_KEY
printf '\n'
export GROQ_API_KEY
export SCORER_RELAY_TOKEN="$(openssl rand -hex 32)"
python -c 'import json,os; print(json.dumps({"stringData":{"groq-api-key":os.environ["GROQ_API_KEY"],"scorer-hosted-policy":"groq-free-confirmed","scorer-relay-token":os.environ["SCORER_RELAY_TOKEN"]}}))' \
  | k patch secret idea-runtime --type merge --patch-file /dev/stdin
unset GROQ_API_KEY SCORER_RELAY_TOKEN
k rollout restart deployment/tools deployment/scorer
k rollout status deployment/tools
k rollout status deployment/scorer
k scale deployment/model-worker --replicas=0
k wait --for=delete pod -l app=model-worker --timeout=120s
python -m training.verify_score training/data/review-human.jsonl output/section-e/hosted-fallback-score.json \
  --url http://127.0.0.1:8102 --model openai/gpt-oss-120b
k scale deployment/model-worker --replicas=1
```

Restart the port forward if the scorer restarts. To verify the fallback accepted the same input, both probes select the first signed held-out row and save its ID and scoring dimension.

## Model comparison

Provision three independent scoring endpoints as described in the [training README](../../training/README.md). Disable fallback on the base and tuned comparison endpoints. The hosted fallback demo is a separate test. Verify the hosted Free quota before running the comparison.

```sh
python -m training.compare training/data/review-human.jsonl output/section-e/model-comparison.json \
  --training training/data/train-messages.jsonl \
  --base-url http://127.0.0.1:8101 --base-model local-qwen-base \
  --tuned-url http://127.0.0.1:8102 --tuned-model local-qwen-lora \
  --hosted-url http://127.0.0.1:8103 --hosted-model openai/gpt-oss-120b
```

The output retains each attempted example, latency and status, along with comparable-set metrics and a real regression example when a matched example supports one. If no regression is observed or three-way coverage is too low, record that outcome as measured. Never attribute a model error to training without checking the cited evidence for that row.

## Checks executed in this workspace

```sh
python -m training.section_e audit
python -m training.section_e merge --split train
python -m training.section_e merge --split review
python -m training.labels export-train training/data/train-labelled.jsonl output/section-e/train-probe.jsonl
python -m training.labels export-review training/data/review-labelled.jsonl output/section-e/review-probe.jsonl
kubectl --context scd-test apply --dry-run=client --validate=false -f training/model-server/kubernetes.yaml
python -m training.checkpoint training/data/train-messages.jsonl training/output/section-e-full
python -m pytest -q -p no:cacheprovider services eval training/tests
```

The tests returned **145 passed and one skipped**. The optional PostgreSQL integration test had no test database connection string. The held-out export, merges, checkpoint check, and training export stopped at their input checks. No model was trained or deployed and no hosted API call was made. The Kubernetes command above was client-side only.
