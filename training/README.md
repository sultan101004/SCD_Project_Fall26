# Fine-tuning handoff

`data/train.jsonl` contains 384 draft scoring requests across 64 source-disjoint benchmark ideas. `data/review.jsonl` contains 72 requests across 12 separate ideas. All labels and reviewer fields start empty. The inputs use public cards from the committed snapshot.

1. Run `python -m training.prepare` to regenerate the queues. Set the hosted scorer API key in the environment, then run `python -m training.labels label training/data/train.jsonl training/data/train-labelled.jsonl`. Repeat for the review queue. Labelling sends one request per scored dimension and may incur costs.
2. Have a student check at least 60 held-out rows against the cited cards. Correct scores, confidence, reasons, or citations as needed. Enter the reviewer's name in `reviewed_by` only after the check.
3. Run `python -m training.labels export-train training/data/train-labelled.jsonl training/data/train-messages.jsonl` and `python -m training.labels export-review training/data/review-labelled.jsonl training/data/review-messages.jsonl`. Train needs at least 300 labels and the held-out export needs at least 60 human-checked labels.
4. Use Python 3.12 on a CUDA worker with BF16 support. Install `training/requirements.txt` there and run `python -m training.train training/data/train-messages.jsonl training/output --revision MODEL_COMMIT_SHA` with the verified model revision. The CUDA script saves the adapter, merged weights, and training settings. Keep model weights outside Git.
5. Compare the base, trained, and hosted models on the held-out set. Record agreement, response validity, citation validity, latency, and cost before making any improvement claim.

Actual hosted labelling, human review, CUDA training, and numerical model comparisons are pending.

Run the base and merged models behind a local OpenAI-compatible inference server. Configure a scorer instance per model with `LOCAL_SCORER_URL` and `LOCAL_SCORER_MODEL`. Providing the Anthropic key enables a hosted fallback. Use separate scorer instances with fallback disabled for the base and tuned comparison.

```sh
python -m training.compare training/data/review-labelled.jsonl eval/results/model-comparison.json \
  --base-url http://127.0.0.1:8101 --tuned-url http://127.0.0.1:8102 \
  --hosted-url http://127.0.0.1:8103
```

Record billed cost from the provider's usage record. The script leaves cost empty when it is not available from the endpoint.
