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

## 2026-12-06 · Competition scoring

- **Tool** — Codex
- **Request** — Continue to the next validation dimension after publishing the project checkpoint.
- **AI contribution** — Added a provisional competition score based on a cited direct competitor. Extended the comparison regression test to verify score stability when differentiation changes and abstention when direct competition lacks evidence.
- **Student changes and rationale** — Pending student review.

## 2026-12-06 · Feasibility scoring

- **Tool** — Codex
- **Request** — Continue by scoring the time reserve and the skills and resources needed to build the idea.
- **AI contribution** — Added versioned build readiness reviews, a time-reserve rubric, private plan citations, and validation tests for score boundaries and public source counts.
- **Student changes and rationale** — Pending student review.
