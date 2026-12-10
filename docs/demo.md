# Kubernetes demonstration

Use the gateway from a real Kubernetes deployment. The classroom laptop has a Minikube profile named `scd-test`. Its `idea-completion` namespace is for the rubric update and its `idea-validator` namespace holds the earlier GitHub revision.

## Rehearse the rubric update

Keep this terminal open during the demo.

```sh
kubectl --context scd-test -n idea-completion get pods,pvc
kubectl --context scd-test -n idea-completion port-forward svc/gateway 8082:8000
```

Open [the demo gateway](http://127.0.0.1:8082/). If the port is already forwarded, use the existing tab. Follow [cluster setup](ci-cd.md) on another laptop. To start the earlier revision on this laptop, use `idea-validator` and local port 8081 in the same commands.

### Five-minute walkthrough

1. Register with a demo address, select **Portfolio**, enter **120** hours, and save the profile. Run the sample in **Validate**. Show **GO**, **70.5**, the evidence links, the six scores and **BORDERLINE**. Explain that the estimate is 90 hours and the GO threshold is 70.
2. Change only the available time to **60**, save the profile, run the sample again, and show **NO-GO**. Expand **Required checks** and point out the feasibility gate. Select two completed runs to show the six-dimension comparison. Use [gate checks](evidence/kubernetes-gate-checks.txt) for the evidence, risk, and duplicate cases, which were separate live test requests using clearly labelled synthetic inputs.
3. Enter **60** hours and click **Find ideas**. Open **Agent debate and tool calls** to show the two rounds, cited gaps, and tool events. The app stops at its initial lookup limit. Show the approval control, then click **Run deep search** and read the new lookup count. Point to an evidence ID and follow its link.
4. Open a candidate as a draft, save it, and validate it. Show the checks that still need information. Open **Run trace** on a signed-in validation. Use the captured feasibility challenge and what-if Version 2 if the candidate's live evidence differs. [Challenge](evidence/feasibility-challenge.png), [what-if](evidence/what-if-version-2.png)
5. Open [Operations](http://127.0.0.1:8082/operations) for stage times, collection counts, and tool counters. Return to the terminal to show pods and bound volumes. Open [GitHub Actions](https://github.com/sultan101004/SCD_Project_Fall26/actions) and the report's rollout, network, and Jenkins evidence. Say which Jenkins stage ran.

## Explain how the result is produced

- Sultan can take the profile change, deterministic verdict, Kubernetes rollout and CI. Ammar can take evidence sources, score citations, the challenge, and the what-if demo. Swap roles during rehearsal so both can explain design choices.
- The four scoring groups supply evidence-linked inputs. The Verdict Engine uses fixed gates, weights and thresholds. A run can pause when independent evidence or a required review is missing.
- The evidence snapshot is reproducible. It contains GitHub, Hacker News and manually curated Product Hunt records. The live official Product Hunt connector requires its own token.
- The retrieval benchmark used draft relevance judgments. Give the quoted measurements with that qualification. The deployment uses keyword search when the optional embedding service is unavailable.
- Explain the fine-tuning pipeline and its label review workflow. Present an actual comparison only if the training, reviewed holdout, and comparison have finished.

Allow time for both students to verify and sign the contribution sheet. The [submission status](submission-status.md) records the remaining evidence requirements.
