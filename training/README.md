# Hosted scoring and CUDA training

[Section E draft workflow, blank review packets and verification](../output/section-e/README.md)

`data/train.jsonl` contains 384 draft scoring requests across 64 benchmark ideas. `data/review.jsonl` contains 72 requests across 12 separate ideas. Both use public evidence from the committed snapshot and start with empty labels.

## Exercise the pipeline with synthetic fixtures

```sh
.venv/bin/python -m eval.synthetic_validation output/synthetic-validation
.venv/bin/python -m training.labels export-train \
  output/synthetic-validation/synthetic-train.jsonl \
  output/synthetic-validation/synthetic-train-messages.jsonl
```

This exports 300 synthetic fixture labels with explicit provenance and checks 60 other example rows against schema, citation and rubric anchors. They reuse the published rubric examples and have empty human-review fields. The fixture verdict runner tests separate authored tuning and holdout scenarios. Use these outputs for pipeline checks. The real comparison requires student-checked public-evidence labels.

## Run a six-score hosted pilot

Create an API key in [GroqCloud](https://console.groq.com/keys) and keep the workspace on the Free plan. The pilot uses Groq's hosted `openai/gpt-oss-120b`. It checks the key and model before sending the first scoring request. Run this in Bash from the repo root and paste the key at the hidden prompt.

In Ubuntu Terminal, paste the copied key with **Ctrl+Shift+V** and press Enter. The prompt stays blank. Copy the key itself from the console. Set the policy flag only after checking the workspace is Free; an API key by itself does not verify billing status. A quota failure never switches to another hosted provider.

```bash
SCORER_HOSTED_POLICY=groq-free-confirmed .venv/bin/python -m training.labels label \
  training/data/train.jsonl training/data/train-labelled.jsonl --limit 1 --prompt-groq-key
```

Once the first score is saved, rerun the last command with `--limit 5` to try the remaining dimensions for that idea. Check the labels and their cited cards before scaling up. Each accepted judgment is saved immediately. Use `--wait-for-quota` to retry a row after short resets. For longer resets, wait for the reported time and rerun with the same input and output. [Groq Free plan limits](https://console.groq.com/docs/rate-limits)

Hosted scoring is disabled by default, even with `GROQ_API_KEY` set. To opt in, verify the workspace is Free, then configure the fixed Tools relay. Only Tools receives the Groq key. Tools and the scorer share an internal relay credential; do not add it to Git. The web app still requires one explicit hosted approval per run. Use the local model or rules path if you cannot verify the workspace plan.

```bash
read -rsp 'Groq API key (verified Free workspace): ' GROQ_API_KEY
printf '\n'
export GROQ_API_KEY
export SCORER_HOSTED_POLICY=groq-free-confirmed
export SCORER_RELAY_TOKEN="$(openssl rand -hex 32)"
SCORER_URL=http://scorer:8000 docker compose --profile assist up -d --build --wait
```

The relay uses a fixed internal Tools route and a fixed Groq model. The scorer never calls a hosted provider directly, and Anthropic credentials are not used. The user approval sends the declared scoring fields and supplied evidence excerpts to the selected provider. Do not approve a hosted run with private or personal inputs. `SCORER_MAX_CALLS` caps calls (0–6); measured provider token usage is distinct from configured estimates and does not establish billed cost.

## Export the dataset

After checking the pilot, export `SCORER_HOSTED_POLICY=groq-free-confirmed` and set `GROQ_API_KEY` in your shell or add `--prompt-groq-key` to each `label` command. Use `--limit` on either command to work within the free quota.

```bash
.venv/bin/python -m training.labels label training/data/train.jsonl training/data/train-labelled.jsonl
.venv/bin/python -m training.labels label training/data/review.jsonl training/data/review-labelled.jsonl
.venv/bin/python -m training.labels export-train training/data/train-labelled.jsonl training/data/train-messages.jsonl
```

The training export requires at least 300 valid labels. For held-out evaluation, each student reviews their share of at least 60 rows. The review command shows the rubric, evidence and draft score. It saves the reviewer's name only when they accept the judgment or confirm a correction. It resumes at the next unchecked row.

```bash
.venv/bin/python -m training.review training/data/review-labelled.jsonl --reviewer "Your name" --limit 30
.venv/bin/python -m training.labels export-review training/data/review-labelled.jsonl training/data/review-messages.jsonl
```

## Start a CUDA runner

1. Open [Google Colab](https://colab.research.google.com/), choose **File → Upload notebook**, and select [run-colab.ipynb](run-colab.ipynb).
2. Select **Runtime → Change runtime type → GPU**, connect, and run the first cell. It checks an actual forward and backward pass on the GPU. Free GPU availability varies. [Colab resource limits](https://research.google.com/colaboratory/faq.html#resource-limits)
3. After exporting the training data, upload `training/train.py`, `training/requirements.txt`, and `training/data/train-messages.jsonl` using the notebook's upload cell.
4. Run the smoke-test cell to check one optimizer step. Run the full training cells to save the adapter and training settings and generate merged weights for evaluation.

On an existing CUDA runner, install the pinned requirements in a Python 3.12 environment with CUDA-enabled PyTorch. The trainer uses BF16 on supported GPUs and FP16 on GPUs such as the T4. The notebook and command below use the same [pinned Qwen 1.5B revision](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct/tree/989aa7980e4cf806f80c7fef2b1adb7bc71aa306).

```bash
python -m pip install -r training/requirements.txt
python -m training.train training/data/train-messages.jsonl training/output \
  --revision 989aa7980e4cf806f80c7fef2b1adb7bc71aa306 --smoke
```

Remove `--smoke` for a full run. Keep model weights outside Git.

## Compare the models

Run the pinned base weights and the locally merged LoRA weights in **separate** local model containers. The CPU-only container never downloads weights at runtime. Mount a committed-format, operator-supplied Hugging Face checkpoint directory with `config.json`, tokenizer assets and `*.safetensors`. The tuned directory must come from `training.train`, not a relabelled base directory; retain its `settings.json` and train-input checksum with the demo evidence.

From the repository root, with a real available checkpoint:

```sh
docker network create rubric-models
docker build -t rubric-model-server -f training/model-server/Dockerfile training/model-server
docker build -t rubric-scorer -f services/scorer/Dockerfile .
docker run -d --name rubric-tuned-model --network rubric-models --memory=7g \
  -e MODEL_ID=local-qwen-lora -v "$PWD/training/output/merged:/model:ro" rubric-model-server
docker run -d --name rubric-tuned-score --network rubric-models -p 127.0.0.1:8102:8000 \
  -e LOCAL_SCORER_URL=http://rubric-tuned-model:8000 -e LOCAL_SCORER_MODEL=local-qwen-lora rubric-scorer
```

Do not expose the model container publicly. For the base container, mount the exact base checkpoint revision from the recorded training settings, use the model ID `local-qwen-base`, and expose the scorer on `8101`. CPU speed is not qualified; a GPU-backed OpenAI-compatible endpoint is the alternative when the local host cannot return a response within the scorer timeout. Use a separate third scorer on `8103` whose internal network has a Tools container named or aliased as `tools`. Configure the relay policy/token on both; give the verified free-tier key to Tools only. **Do not enable fallback on the base or tuned endpoints during comparison.**

```sh
python -m training.compare training/data/review-labelled.jsonl eval/results/model-comparison.json \
  --training training/data/train-messages.jsonl \
  --base-url http://127.0.0.1:8101 --base-model local-qwen-base \
  --tuned-url http://127.0.0.1:8102 --tuned-model local-qwen-lora \
  --hosted-url http://127.0.0.1:8103 --hosted-model openai/gpt-oss-120b
```

The evaluator refuses to score overlapping ideas or fewer than 60 valid reviewed rows. It reports coverage and matched-set errors separately, rejects responses from the wrong model, hashes both exact inputs, and includes an observed regression only when the tuned score actually misses the human label by more than the base score. Record billed cost from verified provider usage; unknown cost stays empty. Never report test fixtures or a fallback call as a successful tuned-model comparison.

For the fallback-only demonstration, use a separate scorer instance with the real local endpoint and the explicitly configured Free-plan Tools relay. Run one reviewed example locally; stop only that demo's model container, resend the same request, and verify the response `model` now names the hosted provider. Restore that model container afterwards.

## Select verdict thresholds without evaluating on the tuning data

Collect two separate student-reviewed JSONL sets from actual validations. Each line has the saved verdict input as `request`, the student's independent `expected` verdict, and `reviewed_by`. Each set should cover each verdict class. Keep all versions of each idea in one set, and exclude all model-training ideas. Candidate rules should have unique versions.

```sh
python -m eval.verdict select-and-check --tuning TUNING.jsonl --holdout HOLDOUT.jsonl \
  --trained-on training/data/train-messages.jsonl --before config/verdict.json \
  --candidate CANDIDATE.json
```

The selection prefers fewer erroneous GO verdicts on human NO-GO cases, then higher agreement, retaining the original if tied. The output preserves the tuning results and both before/after holdout matrices; the holdout is not used for selection.

To wire real merged weights into the whole application on a sufficiently provisioned host, use the opt-in overlay from the repository root:

```sh
RUBRIC_LOCAL_CHECKPOINT=/absolute/path/to/merged SCORER_URL=http://scorer:8000 \
  docker compose -f docker-compose.yml -f training/model-server/compose.overlay.yml \
  --profile assist up -d --build
```

The overlay exposes no host port for the model worker and limits it to one active request. The development laptop has less RAM than the overlay's 9 GB allowance; use a suitably provisioned host or model runtime and verify latency before claiming live end-to-end model assistance.

The two reviewers can start their independent checks without any hosted API key. Copy the untouched held-out requests to a new file and use blind review:

```sh
cp -n training/data/review.jsonl training/data/review-human.jsonl
python -m training.review training/data/review-human.jsonl --reviewer "Reviewer name" --limit 30 --blind
```

Only actual student decisions should be entered. Work sequentially in the same output file so each session resumes on unchecked rows. The untouched draft file is not itself proof of human checks.
