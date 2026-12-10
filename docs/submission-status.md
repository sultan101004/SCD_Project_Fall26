# CS4032 submission status

[Report.pdf](../output/pdf/Report.pdf) includes the project report and captioned screenshots taken in the running app, GitHub, and live terminal sessions.

## Verified

- Discover and Validate both work in the browser. Discover returns ranked drafts and server-sent progress updates. Validate supports the four checks, six scoring dimensions, challenges, what-if versions, comparisons, and run history.
- The updated Kubernetes deployment returned the expected result for all four gates using labelled test cases. The 120-hour GO and 60-hour NO-GO also ran through the gateway. In a browser, Discover showed two debate rounds and paused for deep-search approval. [Gate results](evidence/kubernetes-gate-checks.txt), [approval](evidence/kubernetes-discover-approval.png), and [operations](evidence/kubernetes-operations.png)
- The committed evidence snapshot contains 1,606 public cards, including six manually curated Product Hunt launches. The official Atom feed collected 50 live launches through Tools and scout. Two Kubernetes jobs left the rehearsal namespace with 56 Product Hunt cards and 1,656 cards overall. GraphQL topic collection remains optional and needs a developer token. [Live collection](../eval/results/product-hunt-live.json) and [terminal capture](evidence/live-product-hunt.png)
- The Minikube test cluster ran the application and both PostgreSQL databases. Validate returned GO at 120 hours and NO-GO at 60 hours. Calico allowed Tools to reach GitHub and blocked the same outbound connection from the gateway. An intentionally unavailable Verdict Engine image failed to roll out while one healthy replica remained. Kubernetes restored the previous image.
- The 25-query comparison indexed all 1,606 cards with Ollama and PostgreSQL. Hybrid retrieval increased recall@5 from 7.51% to 11.08%, precision@5 from 60.0% to 85.6%, and MRR from 0.76 to 1.00. Both strategies reached 100% hit rate@5. The relevance judgments are draft labels, and the earlier Kubernetes recall used a capped denominator. [Keyword](../eval/results/retrieval-keyword.json), [hybrid](../eval/results/retrieval-hybrid.json), and [drift comparison](../eval/results/retrieval-hybrid-drift.json)
- The Operations page displays completed and failed step counts and average latency. The orchestrator emits JSON lines with a run ID, workflow, stage, status, and duration. Counts cover the current orchestrator process.
- Saved Validate runs include the exact Verdict Engine request. New original-idea runs also store the idea, retrieved evidence and any accepted hosted judgments. Live Compose replays reproduced both worked-example cards and regenerated the recorded upstream scores and exact verdict for a saved original idea. [Worked examples](../eval/results/verdict-replay.json) and [original-idea replay](evidence/live-hybrid-and-replay.png)
- Hosted scoring requires run-level approval and follows a configurable cap of up to six calls. An operator can set a quoted cost estimate. The rules path stays available for runs without hosted scoring.
- A local Jenkins controller ran the gateway verification stage. Build #1 produced the expected failure when pointed at a closed port. Build #2 passed both worked examples against the Compose gateway. [Failure](evidence/jenkins-gateway-failure.png) and [success](evidence/jenkins-gateway-success.png)
- Jenkins also ran the nightly retrieval stage manually against both Kubernetes namespaces. The snapshot deployment passed at 60% precision@5. The expanded corpus returned 17.6% against the original relevance labels and failed the gate. New corpus cards require separate relevance review. [Results](../eval/results/retrieval-jenkins.json), [failure](evidence/jenkins-nightly-failure.png), and [success](evidence/jenkins-nightly-success.png)
- Jenkins authenticated to a local registry, pushed and pulled 11 commit-tagged images, loaded them into the test node, and used a kubeconfig credential to roll out the rehearsal namespace. Build #2 reused the images verified in build #1 after Kubernetes recovered. Both verdict checks passed after release. [Release record](../eval/results/jenkins-credentialed-release.json) and [console capture](evidence/jenkins-credentialed-release.png)
- The synthetic exercise exported 300 fixture labels, ran 60 automated schema, citation and rubric checks, and compared two rulesets on fictional verdict scenarios. Its reference labels are authored examples, with zero human reviewers. The production rules and the assignment's human-review dataset were preserved. [Fixture results](../eval/results/synthetic-validation.json)
- All six model rubrics contain anchors and worked examples from 0 to 5. The scorer includes the relevant rubric in each request. [Rubrics](../rubrics/) and [Groq and Colab setup](../training/README.md)
- The Groq Free CLI pilot saved a demand-and-pain judgment from GPT-OSS 120B with a valid evidence citation. [Pilot capture](evidence/groq-free-first-label.png)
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

- Collect at least 300 accepted training labels and 60 student-checked held-out labels. Train the LoRA model on a CUDA runner, serve it, and compare base, tuned, and hosted scorers. Verify the live hosted fallback and record a measured failure case.
- Verify the automatic Jenkins timer and a GHCR publication and deployment after merge. The local credentialed release is recorded above.
- Review the 25 draft retrieval judgments and independently label a verdict holdout for threshold calibration.
- Check the contribution record against both members' records, add both signatures, and submit through GCR.

## Rebuild the report

Update `scripts/build-report.py` or the screenshot files, then run `python scripts/build-report.py` with ReportLab and the DejaVu fonts installed. The script writes `output/pdf/Report.pdf` from the report body, measured retrieval results, and original screenshot files.
