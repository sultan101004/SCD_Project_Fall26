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

## Read the competition score

In a practice revision of your tabletop benchmark, compare with **D20 Bench** using its retrieved source. Select **Same users and features, no meaningful gap** and rerun. Under **Dimension scores**, the same comparison yields **Competition 3/5** and **Differentiation 2/5**. The alternatives check stops the run with **NO-GO**.

If you can describe a meaningful gap, revise the comparison and rerun. Differentiation rises to **3/5** and the alternatives check passes. Competition stays at **3/5** because the same direct competitor exists.

The `competition@v1` baseline uses one direct competitor from your review and cites the matching retrieved source. It uses the midpoint provisionally and leaves confidence at zero until there is independent assessment. A different audience or feature set yields an abstention, since that comparison alone cannot tell us how crowded the market is.

## Score build feasibility

Open **Edit latest → Build estimate → Skills and resources**. With your 80-hour benchmark, mark the skills and tools you have and write a short note. For a practice review, use `I can write and test Python on my laptop.` Save and validate with 110 hours available. The **Feasibility** row should show **5/5** and a 30-hour reserve. Open its citation to see the plan and hours used for that run.

Run the same version with 80 hours available. The hours check still passes, and the score drops to **2/5** because the plan has no time in reserve. Try 110 hours again with a new version that records a missing resource. The time check passes and the score drops to **1/5**.

Under `feasibility@v1`, a plan needs at least 20% of available time in reserve for **5/5**. A reserve from 10% to under 20% gives **4/5**, and a smaller positive reserve gives **3/5**. Planned learning caps the score at 3, and a missing skill or resource caps it at 1. An estimate over the available hours gives 0. Reviews and estimates are self-reported, so the baseline uses provisional confidence. The scorer abstains if either the estimate or the review is missing.

The plan citation is stored as private run input evidence. It can support the feasibility score without adding a source or platform to the public evidence check. Opening a saved run shows the hours and note it used.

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

To collect posts and repositories outside Docker, also start `python -m uvicorn services.tools.api:app --port 8005` and run `python -m services.scout.main`.

## Service contract

- `POST /verdict` returns the verdict card, resolved evidence links, and the what-if preview. `POST /whatif` returns the preview for the same inputs.
- `GET /health` and `GET /ready` expose probes. `GET /docs` and `GET /openapi.json` expose the API contract.
- M11 expects relevant evidence and vetted gate facts from upstream services. The knowledge base assigns the same `independence_key` to chunks or reposts that trace back to the same source. Each dimension supplies a score with valid citation IDs or explicitly abstains using `score: null` and zero confidence.
- The confidence formula and thresholds use the brief's starting values. If a weighted score falls below 50, it gives NO-GO even when a dimension is below the floor, following the brief's decision flow. The sensitivity check uses the least-confident dimension as specified in §5.3.
- A what-if preview searches single-dimension improvements in half-point increments, including a final partial step up to 5. A borderline GO looks for a stable GO. Applying a change to an idea and saving a new version will be part of the Validate workflow.

The rules live in [config/verdict.json](config/verdict.json). To use a different rules file, set `VERDICT_CONFIG_PATH` before starting the service. Update the version fields when changing rules or profile weights.

## Kubernetes

Render the M11 manifests with `kubectl kustomize k8s/verdict`. To run on a local Minikube cluster, load the Docker image built above and deploy to the `idea-validator` namespace.

```sh
minikube image load idea-verdict:dev
kubectl apply -k k8s/verdict
kubectl -n idea-validator rollout status deployment/verdict
kubectl -n idea-validator port-forward service/verdict 8000:8000
```

Kustomize generates the rules ConfigMap from the same JSON as the local service. Resource requests and limits are provisional pending measurement.

## Remaining project work

1. Add evidence-backed scoring for the other dimensions, model-assisted judgment, and the critic. Expand to a third official source and add hybrid retrieval with reranking.
2. Wire up approvals, live traces, what-if versions, and idea comparison.
3. Build the Discover workflow, then evaluate retrieval, train and compare scoring models, and calibrate the verdict rules against human labels.
4. Add the required pull request checks and Jenkins pipeline as the services land. Complete Kubernetes integration, AgenticOps evaluation, and the submission evidence.

See the [AI usage log](docs/ai-usage.md) for the initial implementation record.
