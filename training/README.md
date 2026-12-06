# Hosted scoring and CUDA training

`data/train.jsonl` contains 384 draft scoring requests across 64 benchmark ideas. `data/review.jsonl` contains 72 requests across 12 separate ideas. Both use public evidence from the committed snapshot and start with empty labels.

## Run a six-score hosted pilot

Create an API key in [GroqCloud](https://console.groq.com/keys) and keep the workspace on the Free plan. The pilot uses Groq's hosted `openai/gpt-oss-120b`. It checks the key and model before sending the first scoring request. Run this in Bash from the repo root and paste the key at the hidden prompt.

In Ubuntu Terminal, paste the copied key with **Ctrl+Shift+V** and press Enter. The prompt stays blank. Copy the key itself from the console.

```bash
.venv/bin/python -m training.labels label training/data/train.jsonl \
  training/data/train-labelled.jsonl --limit 1 --prompt-groq-key
```

Once the first score is saved, rerun the last command with `--limit 5` to try the remaining dimensions for that idea. Check the labels and their cited cards before scaling up. Each accepted judgment is saved immediately. Groq's Free plan caps requests and tokens. If you hit HTTP 429, wait for the reported reset and rerun with the same input and output. [Groq Free plan limits](https://console.groq.com/docs/rate-limits)

To enable hosted scoring in the running web app, set `GROQ_API_KEY` in your shell and enable the Compose `assist` profile. If your stack uses a custom Compose project name or port, keep the same options. Open an idea, select **Approve hosted scoring for this run**, and run Validate. An assisted score identifies its model as `rules-based+openai/gpt-oss-120b`. Configure `SCORER_MAX_CALLS` (0–6) for the per-run cap. The optional `SCORER_ESTIMATED_USD` is a configured estimate for that capped run.

```bash
read -rsp 'Groq API key: ' GROQ_API_KEY
printf '\n'
export GROQ_API_KEY
SCORER_URL=http://scorer:8000 docker compose --profile assist up -d --build --wait
```

With only `ANTHROPIC_API_KEY` set, the scorer uses Claude. With both keys set, the scorer selects Groq.

## Export the dataset

After checking the pilot, set `GROQ_API_KEY` in your shell or add `--prompt-groq-key` to each `label` command. Use `--limit` on either command to work within the free quota.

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

Run the base and merged models behind a local OpenAI-compatible inference server. Configure a scorer instance per model with `LOCAL_SCORER_URL` and `LOCAL_SCORER_MODEL`. Give each of those two instances only its local model settings. Use a separate instance with `GROQ_API_KEY` for the hosted comparison.

```sh
python -m training.compare training/data/review-labelled.jsonl eval/results/model-comparison.json \
  --base-url http://127.0.0.1:8101 --tuned-url http://127.0.0.1:8102 \
  --hosted-url http://127.0.0.1:8103
```

Record billed cost from the provider's usage record. The script leaves cost empty when it is not available from the endpoint.
