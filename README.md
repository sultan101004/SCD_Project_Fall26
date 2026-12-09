# Idea Generator with Go / No-Go

CS4032 semester project. The completed system will help students discover ideas that fit their profiles and validate those ideas using source evidence, scores, and an explainable verdict.

The project currently includes the Verdict Engine (M11), a Validate flow through the web gateway (M1) and orchestrator (M3), PostgreSQL-backed user data (M2), and a searchable Hacker News and GitHub evidence collection (M4, M5, M6).

## Try the Validate flow

From the repository root, start the services and PostgreSQL with Docker Compose.

```sh
docker compose up -d --build --wait
```

Open [the Validate page](http://127.0.0.1:8080). Run the sample with the default profile, then change available hours from 120 to 60 and run it again. The sample needs 90 hours, so you can see where the engine stops. Next, try exactly 90 hours and change the goal to see how the dimension weights move.

1. The browser sends your goal and hours to the gateway using `POST /validate` and receives a run ID.
2. The orchestrator combines those inputs with a saved sample idea, scores, and evidence, then sends them to the Verdict Engine.
3. The engine checks the rules and returns its decision. The page checks `GET /runs/{run_id}` until it has the verdict and can show the reason.

The scores and evidence in the worked sample are synthetic. Original ideas search the local collection of public posts. PostgreSQL stores validation runs and their results. Only the gateway port is published on the local machine.

To stop the demo, run `docker compose down`. The named database volume keeps the saved profile across stops and starts. Set `VALIDATE_PORT` when starting Compose to change the local port.

## Save a profile

Set the goal to **Course project** and enter **100** hours. Click **Save profile** and refresh the page. The app should reload those values. Now enter **89** hours and click **Run validation**. That verdict uses 89 hours. Refresh again to see the saved 100 hours.

The page reads the current profile with `GET /profile` and replaces it with `PUT /profile`. Before the first save it uses the sample defaults. The profile service applies its [SQL migrations](services/profiles/migrations) at startup.

## Try an account

Open **Sign in**, choose **Create an account**, and enter a test email such as `student@example.com` and a password of at least 15 characters. Save a profile, sign out, and sign in again to see those settings restored. The local guest profile is separate. Use a private browser window and another test email to see how a second account starts with the sample defaults.

The gateway sets a session cookie on registration or sign-in. The profile service uses that session to find the account that owns the saved profile. The database stores salted password hashes and expiring session token hashes. Sign-out revokes the current session. The localhost demo uses HTTP. Set `AUTH_COOKIE_SECURE=1` on the gateway when serving the app over trusted HTTPS.

## Reopen a saved run

Sign in, validate the sample with **90** hours, then run it with **89** hours. Refresh the page and open the earlier run from **Run history**. Its verdict card still shows the original 90 hours. Opening it leaves the current profile form as entered.

The gateway exposes `GET /runs` for the signed-in account. It returns the newest 20 runs and a cursor for older results. A run holds a copy of the profile used for that request and the full verdict if it completed. The history starts with runs created after persistent storage was added. If a worker stops mid-run and no result arrives within 30 seconds, the run is marked failed when storage is next checked. Guest validation still works through the run's ID.

## Submit and revise an idea

1. Sign in and choose **New idea**. Enter a title, the problem, and who has it. Save the idea as version 1.
2. Run validation. The app searches its local evidence collection and lists matching results in the verdict card. Check **Required checks** to see which rule decided the verdict.
3. Choose **Edit latest**, change the target users, and save version 2. Use the **Version** picker to see both descriptions. Reopen the first run from **Run history** to see that its verdict still belongs to version 1.

`POST /ideas` creates an idea and its first version. `GET /ideas` returns the latest version of each of your ideas. `GET /ideas/{idea_id}/versions` lists revisions. `POST /ideas/{idea_id}/versions` uses `expected_version` to prevent an edit from overwriting work in another tab. For an original validation, send an `idea` object containing `idea_id` and `version` alongside `goal` and `available_hours`. PostgreSQL links the run to that version.

## Collect public evidence

With Compose running, collect recent Ask HN and Show HN stories and public GitHub repositories.

```sh
docker compose run --rm --build scout --per-feed 24
```

The scout (M4) asks the tool service (M5) for stories from the [official Hacker News API](https://github.com/HackerNews/API) and for public repositories from the [GitHub repository search API](https://docs.github.com/en/rest/search/search#search-repositories). GitHub collection uses fixed searches for tabletop game masters, study planners, and project planners. Use `--source github` or `--source hackernews` to refresh one platform.

The tool service cleans the text, skips unavailable stories and non-public or archived repositories, caches responses, and spaces out requests per platform. The scout saves one card per source ID in the local knowledge base (M6). Collecting the same ID again updates its card. If a Hacker News story links directly to a repository we collected, search returns one match for that project.

Sign in and validate an original idea. The orchestrator sends the idea text to PostgreSQL full-text search on this computer. The verdict card lists matching posts and repositories, with the highest-ranked matches from each platform near the top. A sample idea to try is **Tabletop game master benchmark**.

The evidence check needs three independent sources across two platforms. Passing it moves the run to the effort check.

## Add Product Hunt as a third source

Create a developer token at [producthunt.com/v2/oauth/applications](https://www.producthunt.com/v2/oauth/applications) and keep it out of the repository.

```sh
cp .env.example .env     # then set PRODUCT_HUNT_TOKEN
docker compose up -d --build --wait
docker compose run --rm scout --source producthunt
```

The tool service calls the official GraphQL API for ten fixed topics, caches results for 30 minutes and spaces requests out. Only public https product pages are kept. Without a token the service answers 503 and `--source all` skips Product Hunt, so the other sources keep working. Cards from Product Hunt show the source **Product Hunt** in the evidence list.

## Collect many more cards

```sh
docker compose run --rm --build scout --depth 3                       # all sources, 300 results per theme or topic
docker compose run --rm -v "$PWD/data:/data" scout --depth 3 --snapshot /data/cards.jsonl
docker compose run --rm -v "$PWD/data:/data" scout --from-snapshot /data/cards.jsonl   # offline reload
```

`--depth 1-5` sets how many pages to read for each of the 25 GitHub topics and 25 Hacker News search themes. The Hacker News search comes from the official [HN Search API](https://hn.algolia.com/api). Stories seen in a feed and in a search are saved once. Depth 3 takes about 15 minutes because GitHub allows ten searches a minute without a token. The committed sample has 1,606 cards from Hacker News, GitHub, and Product Hunt. It can be reloaded offline. [Snapshot provenance](data/README.md)

## Measure retrieval quality

[eval/retrieval/queries.jsonl](eval/retrieval/queries.jsonl) holds 25 queries, each labelled with the cards in [data/cards-snapshot.jsonl](data/cards-snapshot.jsonl) that answer it. Load the snapshot, then run the evaluation against a reachable knowledge service (for example a local `uvicorn services.knowledge.api:app --port 8004`).

```sh
docker compose run --rm -v "$PWD/data:/data" scout --from-snapshot /data/cards-snapshot.jsonl
python -m eval.retrieval.evaluate --knowledge-url http://127.0.0.1:8004
```

It writes `eval/results/retrieval.json` and exits with status 1 if recall@5, precision@5, hit rate@5 or MRR falls more than 0.02 below the [baseline](eval/retrieval/baseline.json). The current full-text run reached 7.51% recall@5, 60% precision@5, 100% hit rate@5 and 0.76 MRR. Recall uses all relevant cards for each query. Labels were drafted by matching intent terms in the snapshot and are awaiting student review. Run with `--write-baseline` after an intended change.

Compare full reports for the same queries with `python -m eval.retrieval.drift BEFORE.json AFTER.json`. The [recorded comparison](eval/results/retrieval-drift.json) includes per-query rank and recall changes.

To enable hybrid retrieval, run Ollama with `ollama pull nomic-embed-text` and set `EMBEDDING_URL` to the Ollama URL reachable by the knowledge service. Recreate the service with that environment and index the existing cards with `docker compose exec knowledge python -m services.knowledge.index`. The service combines keyword and semantic ranks when the index is ready. It uses keyword results if an embedding service is unavailable or the query has no keyword matches. The search API supports source, published date and niche filters.

Run the same evaluation with `--strategy keyword` and `--strategy hybrid`, writing to different files with `--output`. An explicit strategy makes the evaluation exit unsuccessfully if the service falls back. The 1,606-card local index reached 85.6% precision@5 and 11.08% recall@5 with hybrid search. Read the [matched-query comparison](eval/results/retrieval-hybrid-drift.json) and [terminal capture](docs/evidence/live-hybrid-and-replay.png).

## Explore niches for Discover

After starting Compose, load the committed cards and ask the gateway for a niche report.

```sh
docker compose run --rm -v "$PWD/data:/data:ro" scout --from-snapshot /data/cards-snapshot.jsonl
curl -fsS http://127.0.0.1:8080/niches \
  -H 'Content-Type: application/json' \
  -d '{"niche":"note-taking"}' | python3 -m json.tool
```

Send `{}` to explore all six starter niches. The analyst (M7) uses phrases to find matching cards in PostgreSQL and counts distinct projects or independent posts in each of the last 12 complete UTC months. The trend compares the last three complete months with the preceding three. It needs at least six matches across those months, and a change of at least three matches and 25% to call it rising or falling. If a topic exceeds the 250-card read limit, the report flags the partial counts and withholds the trend.

Try opening a link in `gap_signals`. It may point to an Ask HN request for a tool or a Hacker News post describing a firsthand problem. A launch post can describe both the problem and an existing solution. Read the post and explain in one sentence what the person needed. Counts describe activity in the collected cards and depend on what was collected.

## Propose a project from the evidence

With the snapshot loaded, open [the app](http://127.0.0.1:8080). Set the goal to **Portfolio**, enter **30** available hours, and choose **Find ideas**. Leave the niche set to **Any niche** for a ranked list. Open **Evidence and comparison** to see why a proposal survived. If you're signed in, choose **Open draft** to review its title, problem, audience, and build tasks in the idea editor. **Save idea** creates a version in your own library.

**Run progress** shows each stage as it starts. Expand it again after the results arrive to see which steps ran. The browser uses a server-sent event stream from `POST /discover/events`. The same run returns its ranked list on that connection. Progress is available on the current page.

The same request works against the API.

```sh
curl -fsS http://127.0.0.1:8080/discover \
  -H 'Content-Type: application/json' \
  -d '{"profile":{"goal":"portfolio","available_hours":30}}' | python3 -m json.tool
```

Each candidate includes a linked problem excerpt, a build estimate, and a short demo. Try changing `available_hours` to `10` and see which projects still fit. You can narrow the request by adding `"niche":"2d-game-tools"`. The committed snapshot can return no supported ideas for that niche. The generator (M8) uses three starter plans and requires the source excerpt to match the problem behind a plan. Estimates are starting assumptions for the student to revise.

Look at the candidate's `overlap_review` to see its closest cited comparison. The skeptic looks for a possible duplicate in the niche's retrieved cards. The critic (M12) checks the description and shows a quote for each confirmed feature. A candidate goes to `rejected` only when a single comparison card confirms every feature required by its demo. Partial matches stay in `candidates`. The checks use phrase rules and the retrieved descriptions, so an unconfirmed feature can still exist in the tool.

Open each survivor's `verdict_preview` to see its verdict and first required follow-up. Discover uses Validate's evidence search and rules-based scoring, then calls the same Verdict Engine. Previews leave the legal and safety review and the student's comparison pending. They use temporary identifiers and skip run history. Discover ranks GO, PIVOT, INSUFFICIENT EVIDENCE, and NO-GO in that order, then uses any combined score and the number of passed checks. Ties keep the proposal order.

## Estimate build effort

With an original idea selected, choose **Edit latest** and use **Add task** under **Build estimate**. For the benchmark example, try 20 hours for writing scenarios, 35 for building the scorer, and 25 for testing and packaging. Save the new version to record the 80-hour estimate.

With 110 available hours and sufficient evidence, the 80-hour version passes **Fits available hours**. Add a 50-hour task in another version to see **NO-GO** and a 20-hour shortfall. Open the earlier run in history to see its original estimate.

The profile service stores `build_tasks` on the idea version. The orchestrator sums those hours and sends the total to the Verdict Engine. Each run saves the estimate it used. Older versions open with an empty task list.

## Review legal and safety blockers

Open **Edit latest** for a version that fits your hours. In **Legal and safety review**, consider what data this version would use, whether you have permission, and who could be harmed. With the tabletop benchmark, try this practice scenario using a test idea.

1. Select **Blocker found** and enter `We lack permission to publish private playtest logs`. Save and validate. With enough evidence and time, the verdict is **NO-GO** and names the blocker.
2. Revise the plan to use scenarios you write yourself. Select **No blocker found** and explain the change. Save and validate again. The risk check passes based on your review, and the check for existing alternatives is next.
3. Reopen the blocked version's verdict from **Run history** to see its original finding.

The profile service stores a self-reported `risk_review` on the idea version. The orchestrator saves a copy on the run and passes the review outcome to M11. Older versions start at **Review pending**. The evidence-backed risk score belongs to the later scoring stage.

## Compare with an existing alternative

1. Run a version that fits your hours and has a completed legal and safety review. Under **Retrieved evidence**, pick a result that describes a comparable product. Copy its link address.
2. Open **Edit latest → Existing alternatives**. Select how the alternative overlaps, enter the product name, paste the link, and explain your finding.
3. Save and validate. For a practice run, try **Same users and features, no meaningful gap**. The comparison gives Differentiation **2/5**, and M11 returns **NO-GO** with the name of the alternative. Then describe a specific capability the existing product leaves out, save with **Same users and features, meaningful gap**, and run again. At **3/5**, the alternatives check passes. The combined verdict waits for scores on the remaining dimensions.

The comparison uses the student's finding about one product. Its source URL must match a result retrieved by that run. An unavailable source keeps the check pending, and saving a URL does not add to the source count. A retrieved product with different users or core features passes this check without assigning a Differentiation score. A cited overlap uses the two levels in `alternative-comparison@v1`, and confidence is left at zero pending independent scoring. The idea version and its runs preserve the comparison.

## Score demand and pain

Run your benchmark again and look under **Dimension scores → Demand and pain**. Compare the explanation there with **Retrieved evidence**. A benchmark launch shows that someone built a tool. A firsthand report from someone struggling to evaluate game masters would support demand. If the scorer cannot find a qualifying report, it shows **Abstained**.

To see a score with the current demo collection, create a practice idea called **Tenant admin account recovery checklist** for Microsoft 365 tenant admins. Enter `Microsoft tenant admins get locked out of their tenant admin account.` as the problem. The demand row should show **2/5** and link to one firsthand report. Click the citation to jump to its evidence card.

The `demand-pain@v1` baseline checks Ask HN excerpts for a firsthand difficulty and at least two descriptive words from the idea's problem in the same sentence. It groups reports by a shared word pair and counts one per independent source. One, two, and three reports give **2**, **3**, and **4** out of 5. A **5** needs at least four independent reports, including two that explicitly describe recurring pain. The result cites the qualifying evidence and records the counts. Exact wording and the limited source set can cause it to miss relevant reports.

This phase adds a rules-based scorer. The model-assisted judgment and confidence calibration in the brief are still to come. The scorer can show a partial result when the verdict stops at a required check. A combined score still needs supported scores for all six dimensions.

## Score the other dimensions

Run an idea that has a build estimate, a completed legal and safety review and a source-linked comparison. **Dimension scores** now fill in all six rows, and the verdict card shows a combined score and a GO, PIVOT or NO-GO decision. Every number cites retrieved evidence, and a score with nothing to cite shows **Abstained**.

| Dimension | Rubric | How it is scored |
| --- | --- | --- |
| Demand and pain | `demand-pain@v1` | Independent firsthand reports in Ask HN posts. |
| Competition | `competition-density@v1` | Distinct matching products (repositories and Show HN launches). Discussions do not count. Zero products scores 5, one scores 4, and ten or more score 1.5. |
| Differentiation | `alternative-comparison@v1` | Your comparison finding. Overlap with no gap scores 2, overlap with a gap 3, and different users or features 4. |
| Feasibility | `feasibility-margin@v1` | The share of your available hours the plan uses. At most half scores 5 and all of them scores 2.5. |
| Risk | `risk-score@v1` | Concerns your review accepted cost half a point each. Concerns raised only by similar projects cost half a point each, up to one point. |
| Learning value | `learning-value@v1` | Skill areas exercised, CV-ready outcomes (public artifact, measurable result, deployed system) and your goal. |

Try the Risk score by writing a problem that mentions personal data and an unofficial API, and compare it with a plain scheduling idea. The reason lists the concerns it found. Rules and the numbers behind each band are in [services/orchestrator](services/orchestrator). The scores are rules-based baselines. Their thresholds and bands are not tuned against human labels yet.

## Model-assisted scoring

A hosted model can add a judgment to each rules-based score. Code, not the model, decides the final number. The model sees the rubric meaning, the idea and the retrieved evidence as data, and it must reply with JSON that cites only evidence it was given. The orchestrator averages its score with the rules score in half points, adds its valid citations, raises confidence when the two agree and lowers it when they differ by more than a point and a half. Any failure keeps the rules score, so validation never depends on the model.

[Set up the free Groq scoring pilot and run the app with the assist profile.](training/README.md#run-a-six-score-hosted-pilot)

The hosted scorer uses [versioned rubrics with six score anchors and worked examples](rubrics/). The lower and higher anchors guide judgments across the full score range.

Model-assisted rows show a model name such as `rules-based+openai/gpt-oss-120b`, and the reason says whether the model agreed. The fine-tuned 1B to 3B model (M10) is still to come. This service is the slot it plugs into: `POST /score` takes a rubric, an idea and evidence and returns a score, confidence and cited ids.

## Replay a verdict and compare rule changes

Download a completed run's JSON from `/runs/{run_id}` in the same browser session. Run `python -m eval.verdict replay RUN.json` from the repo root. The command reuses the stored evidence, facts and scores and checks the result against the saved verdict. Use `--rules` with the original config when replaying a run from a different rules version.

To compare candidate thresholds or weights, create a JSONL file with each run's `verdict_input` as `request`, the independently reviewed verdict as `expected`, and the reviewer name as `reviewed_by`. Run `python -m eval.verdict calibrate REVIEWS.jsonl --before config/verdict.json --after CANDIDATE.json`. The report includes both confusion matrices and the count of GO predictions on human NO-GO cases. Use separate ideas from the scoring model's training set.

## Redis caching

Compose and the full Kubernetes deployment configure a private Redis cache for evidence search and verdicts. PostgreSQL remains authoritative. Retrieval entries expire after five minutes and new ingests change the cache revision. Verdict entries include the profile, evidence, scores, rubric versions and active rules. Internal `/search`, `/verdict` and `/whatif` responses report `hit`, `miss` or `bypass` in `X-Cache`.

## Challenge a score

Open a run of one of your own ideas and press **Challenge this score** under a dimension. A skeptic looks for evidence against that score. A critic re-checks the claim from the cited evidence alone. If the critic cannot confirm it, the score stands and the card says why. If it confirms the claim, the Verdict Engine lowers that score by 0.5 and its confidence by 0.1 and saves the result as a new run. The original run does not change, and the new card lists its challenges. The same claim is not raised twice.

Try it on **Demand and pain** when the score rests on two independent sources, and on **Feasibility** when the plan uses less than three quarters of your hours (the critic defends it).

## Apply a what-if change

When a verdict is PIVOT, **What could improve the result?** can propose a change, for example raising Feasibility to 4.5. Choose **Apply as a new version**, edit the idea so it does what the proposal says (for example reduce the build tasks), and save. The app stores the next version, links it to the proposal, and validates it with the same profile. Version 2's card shows the projected score next to the actual one. An edit that changes nothing is refused, and only the orchestrator can record where a version came from.

## Compare two ideas

In **Run history**, tick two completed runs of your ideas and choose **Compare the 2 selected runs**. The table lines them up on all six dimensions, the combined score, the verdict and the profile used. A gap under a quarter point is a tie. If the runs used different goals or hours, the summary says so, because weights and feasibility then differ.

## Try the Verdict Engine directly

From the repository root, run the service with Docker.

```sh
docker build -f services/verdict/Dockerfile -t idea-verdict:dev .
docker run --rm -p 127.0.0.1:8000:8000 idea-verdict:dev
```

In another terminal, send the example.

```sh
curl --fail-with-body -sS http://localhost:8000/verdict \
  -H 'Content-Type: application/json' \
  --data-binary @examples/worked_example.json
```

The result is GO with a score of 70.5 and BORDERLINE stability. One of the reported flips is PIVOT when the feasibility weight drops from 25 to 20. An example with three cited chunks from fewer than three independent sources returns INSUFFICIENT_EVIDENCE.

## Develop locally

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q services
mypy --strict --explicit-package-bases services
ruff check .
```

To run the Validate flow outside Docker, point `DATABASE_URL` and `EVIDENCE_DATABASE_URL` at reachable PostgreSQL databases for profiles and evidence. Then start one command per terminal from the repository root after activating the same environment.

```sh
python -m uvicorn services.verdict.api:app --port 8002
python -m uvicorn services.orchestrator.api:app --port 8001
python -m uvicorn services.profiles.api:app --port 8003
python -m uvicorn services.knowledge.api:app --port 8004
python -m uvicorn services.gateway.api:app --port 8080
```

To collect posts and repositories outside Docker, also start `python -m uvicorn services.tools.api:app --port 8005` and run `python -m services.scout.main`. To enable Discover, start `python -m uvicorn services.niches.api:app --port 8006`, `python -m uvicorn services.ideation.api:app --port 8007`, and `python -m uvicorn services.critic.api:app --port 8008`.

## Service contract

- `POST /verdict` returns the verdict card, resolved evidence links, and the what-if preview. `POST /whatif` returns the preview for the same inputs.
- `GET /health` and `GET /ready` expose probes. `GET /docs` and `GET /openapi.json` expose the API contract.
- M11 expects relevant evidence and vetted gate facts from upstream services. The knowledge base assigns the same `independence_key` to chunks or reposts that trace back to the same source. Each dimension supplies a score with valid citation IDs or explicitly abstains using `score: null` and zero confidence.
- The confidence formula and thresholds use the brief's starting values. If a weighted score falls below 50, it gives NO-GO even when a dimension is below the floor, following the brief's decision flow. The sensitivity check uses the least-confident dimension as specified in §5.3.
- A what-if preview searches single-dimension improvements in half-point increments, including a final partial step up to 5. A borderline GO looks for a stable GO. Applying a change to an idea and saving a new version will be part of the Validate workflow.

The rules live in [config/verdict.json](config/verdict.json). To use a different rules file, set `VERDICT_CONFIG_PATH` before starting the service. Update the version fields when changing rules or profile weights.

## Kubernetes

See [cluster and Jenkins setup](docs/ci-cd.md) for the full app, collection jobs, and the test-cluster procedure. The commands below run the Verdict Engine by itself.

Render the M11 manifests with `kubectl kustomize k8s/verdict`. To run on a local Minikube cluster, load the Docker image built above and deploy to the `idea-validator` namespace.

```sh
minikube image load idea-verdict:dev
kubectl apply -k k8s/verdict
kubectl -n idea-validator rollout status deployment/verdict
kubectl -n idea-validator port-forward service/verdict 8000:8000
```

Kustomize generates the rules ConfigMap from the same JSON as the local service. Resource requests and limits are provisional pending measurement.

## Remaining project work

Use the [Kubernetes demo walkthrough](docs/demo.md) to rehearse the rubric checks.

The Groq pilot saved its first judgment. Complete the training labels, student review, CUDA fine-tuning, and model comparison. Independently review retrieval and verdict labels for evaluation and calibration. The full Jenkins release and the live Product Hunt connector need credentials. See the [submission status](docs/submission-status.md).

See the [AI usage log](docs/ai-usage.md) for the initial implementation record.
