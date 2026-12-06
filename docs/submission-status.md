# CS4032 submission status

[Report.pdf](../output/pdf/Report.pdf) includes the project report and captioned screenshots taken in the running app, GitHub, and live terminal sessions.

## Verified

- Discover and Validate both work in the browser. Discover returns ranked drafts and server-sent progress updates. Validate supports the four checks, six scoring dimensions, challenges, what-if versions, comparisons, and run history.
- The committed evidence snapshot contains 1,606 public cards from GitHub, Hacker News, and Product Hunt. The Product Hunt records were manually curated from public launch pages. The official connector still needs a live run with a developer token.
- The Minikube test cluster ran the application and both PostgreSQL databases. Validate returned GO at 120 hours and NO-GO at 60 hours. Calico allowed Tools to reach GitHub and blocked the same outbound connection from the gateway. An intentionally unavailable Verdict Engine image failed to roll out while one healthy replica remained. Kubernetes restored the previous image.
- A Kubernetes retrieval run measured 60% precision@5, 100% hit rate@5 and 0.76 MRR. The latest Compose run measured 7.51% recall@5 using all relevant cards in the denominator. The earlier cluster summary used a capped denominator and lacks per-query counts for a recall correction. [Current retrieval results](../eval/results/retrieval-compose.json) and [drift comparison](../eval/results/retrieval-drift.json)
- The Operations page displays completed and failed step counts and average latency. The orchestrator emits JSON lines with a run ID, workflow, stage, status, and duration. Counts cover the current orchestrator process.
- Saved Validate runs include the exact input to the Verdict Engine. The Compose replay reproduced both worked-example verdict cards exactly. Calibration can compare a candidate config against a student-labelled holdout. [Replay results](../eval/results/verdict-replay.json)
- All six model rubrics contain anchors and worked examples from 0 to 5. The scorer includes the relevant rubric in each request. [Rubrics](../rubrics/) and [Groq and Colab setup](../training/README.md)
- The Compose Redis smoke check observed cold misses followed by hits for the same search and verdict inputs. A changed profile missed the verdict cache and produced the expected NO-GO. Kubernetes manifests include the Redis deployment and scoped network rules. [Cache smoke check](../.github/scripts/smoke_cache.py)

## Evidence and records

- [Discover results](evidence/discover.png) shows the ranked drafts and their citations on desktop.
- [Discover on mobile](evidence/discover-mobile.png) shows the draft handoff at a narrow viewport.
- [Profile and GO verdict](evidence/profile-and-verdict.png) shows the 120-hour Portfolio worked example.
- [Insufficient evidence](evidence/insufficient-evidence.png) shows the validation stop for a draft with an incomplete review.
- [Accepted feasibility challenge](evidence/feasibility-challenge.png) shows the critic accepting the objection and lowering the score by 0.5.
- [What-if Version 2](evidence/what-if-version-2.png) shows the difference between the projected GO at 70 and the actual PIVOT at 66 after applying the change.
- [Operations](evidence/operations.png) shows observed step counts and average latency.
- [Kubernetes measurements](evidence/kubernetes-measurements.txt) records PVCs, process CPU and memory, and the HPA reading after release verification.
- [Cluster and rollout terminal](evidence/live-cluster-terminal.png) shows the running pods, bound volumes and Verdict Engine image revisions.
- [Main protection and network probe](evidence/live-network-terminal.png) shows the required checks and the live egress test.
- [Retrieval drift terminal](evidence/live-retrieval-terminal.png) shows current measurements and the regression gate.
- [Verdict replay terminal](evidence/live-replay-terminal.png) shows verified replays, trace IDs and the Redis cache smoke check.
- [Merged pull request](https://github.com/sultan101004/SCD_Project_Fall26/pull/1), [failing check](https://github.com/sultan101004/SCD_Project_Fall26/actions/runs/47636025039), and [passing replacement run](https://github.com/sultan101004/SCD_Project_Fall26/actions/runs/47636172742) record the earlier repository check cycle.
- [Design decisions](design-decisions.md), [AI usage](ai-usage.md), and [contribution draft](contributions.md) cover the supporting records.

## Open requirements

- A hosted model must label the training examples, and a student must check at least 60 held-out examples. LoRA training requires a CUDA runner. The base, LoRA, and hosted comparison, model serving verification, and threshold calibration remain open.
- Provision and run the Jenkins pipeline with a registry credential and the test-cluster kubeconfig. Capture separate successful and failing runs and verify scheduled evaluation.
- Extend retrieval to hybrid search with reranking and verify human-assigned relevance judgments.
- Add live spending estimates, budget approval and replay for upstream tool calls. Expand Discover beyond the small set of starter proposals.
- Capture both Jenkins outcomes and the fine-tuning comparison. Check the contribution record against both members' records, add both signatures, and submit through GCR.

## Rebuild the report

Update the report body or the screenshot files, then run `python scripts/build-report.py` with ReportLab, pypdf and the DejaVu fonts installed. The script combines the body and the evidence appendix into `output/pdf/Report.pdf`.
