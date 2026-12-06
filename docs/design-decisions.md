# Design decisions

## 1. Keep the verdict in deterministic code

**Status** Accepted. Model estimates can be hard to reproduce. We compared letting the model choose the verdict with using it for dimension judgments. The Verdict Engine applies a versioned configuration and owns gates, scoring, and sensitivity. This makes the worked GO at 120 hours and NO-GO at 60 hours repeatable. Scores and citations still depend on retrieval quality. Codex drafted this record from the implementation, with student review pending.

## 2. Use an offline snapshot for baseline tests

**Status** Accepted. A live harvest can change between two runs and make a retrieval regression hard to diagnose. The pipeline loads a committed snapshot and compares the same queries with a stored baseline. Live collection remains a separate operation. The snapshot currently includes 800 cards each from GitHub and Hacker News and six curated Product Hunt cards. Codex drafted this record from the implementation, with student review pending.

## 3. Reject a Discover draft only on complete documented overlap

**Status** Accepted. A tool that covers one feature may leave room for a project. We compared dropping drafts on keyword overlap with checking whether one cited description supports every required feature. The critic uses the complete-match rule, preserves quotes, and sends partial matches to the verdict engine. This conservative choice can leave some duplicates for student review. Codex drafted this record from the implementation, with student review pending.
