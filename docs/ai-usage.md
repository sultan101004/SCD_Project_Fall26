# AI usage log

## 2026-12-05

- **Tool** — Codex
- **Request** — Start the CS4032 Idea Generator with Go / No-Go semester project using the supplied brief and guide.
- **AI contribution** — Drafted the M11 Verdict Engine, JSON contracts, API, worked-example fixture, tests, Dockerfile, Kubernetes manifests, and initial README.
- **Student changes and rationale** — Pending student review. Update this entry after reviewing, accepting, or changing the generated code.

## 2026-12-05 · Sample Validate flow

- **Tool** — Codex
- **Request** — Continue the project and explain each phase with a practical exercise.
- **AI contribution** — Connected the browser, gateway, orchestrator, and Verdict Engine. Added the sample profile form, verdict card, local Compose setup, and tests for run isolation and engine failure.
- **Student changes and rationale** — Pending student review.

## 2026-12-05 · Saved profile

- **Tool** — Codex
- **Request** — Continue with saving the profile across restarts.
- **AI contribution** — Added a PostgreSQL profile service, SQL migration, Save profile button, Compose database volume, and API tests for replacing a profile and handling a failed save.
- **Student changes and rationale** — Pending student review.

## 2026-12-05 · Accounts and sign-in

- **Tool** — Codex
- **Request** — Continue the project with accounts and separate profiles.
- **AI contribution** — Added registration, sign-in and sign-out, hashed passwords and sessions, account-owned profiles and runs, the browser account flow, and tests for account isolation.
- **Student changes and rationale** — Pending student review.

## 2026-12-05 · Run history

- **Tool** — Codex
- **Request** — Continue with persistent validation runs and history.
- **AI contribution** — Moved run status and results to PostgreSQL, added account-scoped history and a browser panel for reopening saved verdicts, and checked that old runs retain their original profile inputs.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Original ideas and versions

- **Tool** — Codex
- **Request** — Continue with submitting original ideas, saving revisions, and linking verdicts to the evaluated version.
- **AI contribution** — Added the idea editor and version picker, private idea and revision APIs, a PostgreSQL migration, and the original-idea validation path that abstains until evidence is available.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · First real evidence source

- **Tool** — Codex
- **Request** — Continue by connecting real evidence to original-idea validation.
- **AI contribution** — Connected the Hacker News API via a bounded tool service and scout, added a deduplicated PostgreSQL collection and full-text search, and surfaced matching stories in verdict cards.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · GitHub evidence

- **Tool** — Codex
- **Request** — Continue to a second evidence platform and explain the insufficient-evidence verdict.
- **AI contribution** — Added public GitHub repository collection, source-aware ranking and duplicate project detection, and source labels on retrieved evidence.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Build effort estimates

- **Tool** — Codex
- **Request** — Continue by estimating the effort for an idea version and checking it against available hours.
- **AI contribution** — Added editable task lists, versioned task storage and run snapshots, an effort check for original ideas, explicit pending risk and duplicate assessments, and regression tests.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Legal and safety self-review

- **Tool** — Codex
- **Request** — Continue from the time check to the next pending validation step.
- **AI contribution** — Added a self-review with a note per idea version, included it in saved runs, and connected the student's finding to M11's risk check.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Existing alternatives

- **Tool** — Codex
- **Request** — Continue from legal and safety review to comparison with existing alternatives.
- **AI contribution** — Added versioned product comparisons that cite a retrieved source, connected two provisional Differentiation levels to M11, and verified the duplicate check and run history.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Demand and pain scoring

- **Tool** — Codex
- **Request** — Continue to the first scoring dimension and explain it with a practical example.
- **AI contribution** — Added a versioned rules-based demand scorer with source deduplication, recurrence counts, citations, and abstention. Integrated it into validation and added an end-to-end test.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Finish Validate

- **Tool** — Claude Code (Sonnet 5.5)
- **Request** — Finish the Validate workflow: Risk and Learning scores, model-assisted scoring, the Challenge button, what-if changes that create a new version, and side-by-side comparison.
- **AI contribution** — Added the Risk, Learning, Competition, Feasibility and Differentiation scorers (the last three were needed so a verdict can reach a combined score), the scoring-model service and blending rules, a skeptic and critic with a Challenge endpoint and button, what-if application with a migration and recorded origin, and a comparison endpoint and table. Each has tests, and the orchestrator image now ships every scorer module.
- **Student changes and rationale** — Pending student review. Review the band tables in the scorers and the blending rule in `services/orchestrator/assist.py`, because they are untuned starting values.

## 2026-12-06 · Evidence collection

- **Tool** — Claude Code (Sonnet 5.5)
- **Request** — Grow the evidence collection: more cards, a third source, and retrieval evaluation on at least 20 hand-written queries.
- **AI contribution** — Added Product Hunt through the tool layer, Hacker News search by theme, paginated GitHub topics, scout depth and snapshot options, and a retrieval evaluation harness with a regression gate.
- **Student changes and rationale** — Pending student review. The retrieval queries and their relevant-card labels were drafted by the AI from the collected snapshot and must be reviewed and corrected by a team member before the numbers go in the report.

## 2026-12-06 · Discover niche reports

- **Tool** — Codex
- **Request** — Start Discover by finding niches and gaps in the evidence collection.
- **AI contribution** — Added phrase-based niche matching, monthly activity counts, cited gap signals, a gateway endpoint, and tests for duplicate evidence and unavailable evidence.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Discover project proposals

- **Tool** — Codex
- **Request** — Continue from niche analysis and use the student's SFML tile editor exercise.
- **AI contribution** — Connected niche evidence to a starter idea generator that returns draft plans, cites problem excerpts, ranks by goal fit, and filters by available hours.
- **Student changes and rationale** — The student proposed the SFML editor and specified press, drag, and release as the tile placement interaction.

## 2026-12-06 · Discover duplicate review

- **Tool** — Codex
- **Request** — Continue with the next Discover phase.
- **AI contribution** — Added a comparison pass that checks the features required by a demo against one published description at a time. The review shows supporting quotes and rejects only complete matches.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Discover verdict previews

- **Tool** — Codex
- **Request** — Continue from the Skeptic and Critic into validation and ranking.
- **AI contribution** — Reused the Validate scoring and verdict path for transient draft previews, kept student reviews pending, and ranked the survivors by their verdict results.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Discover browser flow

- **Tool** — Codex
- **Request** — Continue with a browser view for the ranked Discover results.
- **AI contribution** — Added niche selection, ranked verdict previews, evidence and duplicate details, and a handoff to the existing idea editor. Verified guest access, mobile layout, and signed-in draft saving with a seeded Compose stack.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Discover live progress

- **Tool** — Codex
- **Request** — Continue after the browser Discover workflow.
- **AI contribution** — Added live stage updates for niche evidence, idea drafting, alternative checks, and verdict previews. The browser consumes the same run's final result on the stream.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Full project completion pass

- **Tool** — Codex
- **Request** — Complete the semester project.
- **AI contribution** — Added cluster manifests, delivery checks, a Jenkins pipeline, run timing and an operations page, curated evidence from a third source, and prepared reviewer and training inputs.
- **Student changes and rationale** — Pending student review. Human labels and signatures remain the responsibility of the named reviewers.

## 2026-12-06 · Hosted scoring and CUDA setup

- **Tool** — Codex
- **Request** — Set up hosted scoring and a CUDA runner.
- **AI contribution** — Added a bounded and resumable Claude scoring pilot, a Colab notebook with a CUDA check, and LoRA training support for BF16 and FP16 GPUs.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Free hosted scorer

- **Tool** — Codex
- **Request** — Use a free hosted alternative to the Claude API.
- **AI contribution** — Added GroqCloud GPT-OSS 20B support with structured responses, citation validation, and resume guidance for rate limits.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Evaluation and replay

- **Tool** — Codex
- **Request** — Finish the assignment and diagnose the Groq key prompt.
- **AI contribution** — Added versioned rubrics, persisted verdict inputs, a replay and calibration CLI, and Redis caches. Corrected recall@5 and ran the retrieval drift comparison on the existing queries.
- **Student changes and rationale** — Pending student review. Held-out judgments and signatures require the named students.

## 2026-12-07 · Hybrid search, replay and verification

- **Tool** — Codex
- **Request** — Continue the remaining project work and record actual screenshots in the report.
- **AI contribution** — Implemented and evaluated hybrid retrieval, extended Discover plans, added explicit hosted run approval and a call cap, saved upstream inputs for replay, and added an interactive held-out review command. Ran a live Jenkins gateway check with a deliberately failed build and a successful build, and recorded the terminal and browser evidence in the report.
- **Student changes and rationale** — Pending student review. Both students should check the retrieval relevance judgments and independently review the held-out labels.

## 2026-12-10 · Rubric rehearsal

- **Tool** — Codex
- **Request** — Compare the project with the semester demo rubric and close gaps before the demonstration.
- **AI contribution** — Integrated bounded Discover debate and deep-search approval, parallel scoring roles, owner-only run traces, evidence coverage and tool counters, Free-plan hosted relay, model-serving and calibration tools, and Kubernetes test scripts. Ran the hard gates on the Kubernetes deployment and captured the browser evidence. Rebuilt the report within the page limit.
- **Student changes and rationale** — Sultan created a fresh Groq Free key and ran the first real scoring pilot. Student-held-out review and contribution sign-off are pending.

## 2026-12-10 · Live collection and release rehearsal

- **Tool** — Codex
- **Request** — Finish the remaining training, calibration, collection, and delivery work.
- **AI contribution** — Added and ran the official Product Hunt public feed collector, exercised a credentialed local Jenkins release, and generated synthetic label and calibration fixtures with explicit provenance. Updated the report with original terminal captures.
- **Student review** — The fixture checks are automated. No student judgment or reviewer identity was assigned.
