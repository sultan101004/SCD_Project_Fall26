# GitHub Actions

[CI/CD](../.github/workflows/ci-cd.yml) runs against pull requests targeting `main` and each push to `main`.

- **Code checks** run Ruff, strict mypy, JavaScript syntax checks, and the Python test suite.
- **Docker Compose smoke test** builds the service images, starts the app with fresh PostgreSQL databases, and checks that the worked example returns GO at 120 hours and NO-GO at 60 hours.
- **Publish images to GHCR** runs after both checks pass on a push to `main`. Each app service is published as `ghcr.io/sultan101004/scd_project_fall26-<service>:<full-commit-sha>`. For example, use `verdict` as the service name to pull the Verdict Engine image.

Open a pull request's **Checks** tab to see results and logs. If it has merge conflicts, resolve them and push the updated branch so GitHub can test the merged code.

The smoke test deploys a temporary stack on the GitHub runner. GHCR holds the release images for a host or cluster to pull. The existing Kubernetes manifests cover only the Verdict Engine and target local Minikube.
