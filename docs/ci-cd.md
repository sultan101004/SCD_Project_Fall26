# Delivery and test cluster

[GitHub Actions](../.github/workflows/ci-cd.yml) runs on pull requests and pushes to `main`. Its required jobs are **Code checks** and **Docker Compose smoke test**. The latter builds all app images, validates the Kubernetes manifests, checks the worked example, loads the snapshot for the retrieval gate, exercises Discover in Chromium, and scans images for fixable critical vulnerabilities. Passing pushes publish app images tagged with the full Git SHA.

## Minikube test deployment

Choose a cluster with a NetworkPolicy-capable CNI. The verified local cluster used Kubernetes 1.32 with Calico.

```sh
minikube start -p scd-test --driver=docker --cni=calico --memory=2200 --cpus=2
docker compose --profile '*' build
docker compose --profile '*' config --format json |
  jq -r '.services | to_entries[] | select(.value.build) | .value.image' |
  xargs -r minikube -p scd-test image load
scripts/cluster-secrets.sh
kubectl apply -k k8s
kubectl -n idea-validator wait --for=condition=ready pod -l app=gateway --timeout=180s
kubectl -n idea-validator create job snapshot --from=cronjob/scout --dry-run=client -o json |
  jq '.spec.template.spec.containers[0].args = ["--from-snapshot","/app/data/cards-snapshot.jsonl"]' |
  kubectl -n idea-validator create -f -
kubectl -n idea-validator wait --for=condition=complete job/snapshot --timeout=120s
scripts/cluster-eval.sh idea-validator-scout:dev
kubectl -n idea-validator port-forward svc/gateway 8081:8000
```

The gateway is the HTTP entry point. Port forwarding is sufficient on a local cluster. For the Ingress resource, enable an NGINX Ingress controller in the `ingress-nginx` namespace and route `idea-validator.local` to it. The scorer is scaled to zero until a model is configured and reachable. The two PostgreSQL databases use PVCs and a generated Secret. The test cluster's metrics-server reported 34–58 MiB per app pod in one sample. The gateway HPA reported 40% CPU utilization against its 75% target, with one replica. Use a representative load test before sizing production limits. [Recorded measurements](evidence/kubernetes-measurements.txt)

## Jenkins

Create a Pipeline from SCM pointed at `main` and the root `Jenkinsfile`. The agent needs Docker access, the Compose plugin, kubectl, Git, Bash, OpenSSL, jq, curl, and Python 3. Add a secret-file credential named `idea-validator-kubeconfig` for the test cluster and a username/password credential named `idea-validator-registry` for GHCR publishing. For private images, set up registry pull access in the cluster before deploying.

Jenkins polls SCM, builds and checks the Compose release, publishes SHA-tagged images, deploys them to the test cluster, and runs the gateway smoke test. On release failure the deployment script restores the prior app images. The nightly timer runs the retrieval Job against the current cluster and fails on a baseline regression.

To verify an existing test deployment, select **Build with Parameters** and give `VERIFY_URL` the gateway URL as seen by the Jenkins agent. This mode runs the real 120-hour GO and 60-hour NO-GO HTTP checks and skips registry publication and cluster deployment. Use an empty `VERIFY_URL` for the normal release path.

On the local controller, build #1 failed with a connection refusal at a deliberately closed gateway port. Build #2 passed both verdict checks against the live Compose gateway. [Failed build](evidence/jenkins-gateway-failure.png) and [successful build](evidence/jenkins-gateway-success.png)

To rerun the scheduled retrieval stage immediately, leave `VERIFY_URL` empty and select `EVALUATION_NAMESPACE`. The controller needs a kubeconfig permitted to read the scout CronJob, create and read retrieval Jobs, and read their pod logs in that namespace. The recorded Jenkins nightly-stage run failed on the expanded corpus and passed on the seeded snapshot. [Build #2](evidence/jenkins-nightly-failure.png), [build #3](evidence/jenkins-nightly-success.png), and [measurements](../eval/results/retrieval-jenkins.json)

In a local release rehearsal, Jenkins used username/password and kubeconfig credentials to publish all 11 app images to a loopback registry, pull them, load them into Minikube, and deploy to `idea-completion`. An unauthenticated request returned HTTP 401. Build #1 finished the build, scan, and publish stages before losing the Kubernetes API connection. Build #2 used the same verified commit images and passed the rollout and both gateway smoke tests after recovery. [Release measurements](../eval/results/jenkins-credentialed-release.json) and [console capture](evidence/jenkins-credentialed-release.png)

## Inspect operations

Use **Open trace in Operations** when validating an idea, or paste the run ID into **Validation trace** on `/operations`. The trace updates while the run is active and shows agent steps, tool calls, reported tokens, and supported hosted spend. Local-only calls can report $0. Hosted calls show actual spend only when a cost receipt is available.

The scout CronJob runs at **01:23 UTC** and attempts Hacker News, GitHub, and Product Hunt. Trigger the same collection on demand with `kubectl -n idea-validator create job scout-manual --from=cronjob/scout`. The scout publishes a benchmark after ingestion. The Jenkins retrieval Job also publishes its measurement, including a report that fails the gate. **Retrieval drift** on `/operations` refreshes every 10 seconds and compares the latest report with the checked-in baseline.

The orchestrator publishes per-stage counts and latency at `/metrics`. To find a run's JSON events, use `kubectl -n idea-validator logs deployment/orchestrator` and search for its run ID.
