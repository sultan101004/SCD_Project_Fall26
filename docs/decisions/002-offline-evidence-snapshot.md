# Use an offline snapshot for baseline tests

**Status** Accepted. A live harvest can change between two runs and make a retrieval regression hard to diagnose. The pipeline loads a committed snapshot and compares the same queries with a stored baseline. Live collection remains a separate operation. The snapshot currently includes 800 cards each from GitHub and Hacker News and six curated Product Hunt cards. Codex drafted this record from the implementation, with student review pending.
