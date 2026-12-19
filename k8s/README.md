# Atlas on Kubernetes (local, with kind)

A small, plain-manifest deployment (kustomize, no Helm, no operator) meant to be run on a laptop with [kind](https://kind.sigs.k8s.io/). **kind is for
local testing, not production.** It runs in Atlas's labelled degraded mode without a model (retrieval and sources, no written answer).

```
k8s/base/            namespace, ConfigMap, redis, qdrant (StatefulSet + 1 Gi volume), api, web, PodDisruptionBudgets, Ingress
k8s/observability/   optional: a Prometheus that finds the api pod by annotation (no operator) and loads ops/alerts.yml
k8s/kind-config.yaml a one-node cluster that maps host port 8080 to the ingress controller
```

## Run it (exact commands, from the repository root)

Needs Docker, [kind](https://kind.sigs.k8s.io/docs/user/quick-start/#installation) and kubectl. Use a **separate** kubeconfig so your other clusters and
contexts are untouched:

```sh
export KUBECONFIG=$HOME/.kube/atlas-kind          # PowerShell: $env:KUBECONFIG = "$HOME\.kube\atlas-kind"
docker build -t atlas-api:dev .
docker build -t atlas-web:dev frontend            # the web image bakes in http://api:8000, which is the api Service name below
kind create cluster --name atlas --config k8s/kind-config.yaml
kind load docker-image atlas-api:dev atlas-web:dev --name atlas
kubectl apply -k k8s/base
kubectl -n atlas rollout status deploy/api --timeout=600s    # the first start downloads about 150 MB of models
kubectl -n atlas port-forward svc/web 3000:80                # open http://localhost:3000
```

Optional Prometheus (the flag is needed because the alert rules are shared from `ops/`, outside this folder):

```sh
kubectl kustomize --load-restrictor=LoadRestrictionsNone k8s/observability | kubectl apply -f -
kubectl -n atlas port-forward svc/prometheus 9090:9090       # http://localhost:9090/targets and /alerts
```

Optional Ingress at `http://atlas.localtest.me:8080` (that name resolves to 127.0.0.1):

```sh
kubectl apply -f https://kind.sigs.k8s.io/examples/ingress/deploy-ingress-nginx.yaml
kubectl -n ingress-nginx wait --for=condition=ready pod -l app.kubernetes.io/component=controller --timeout=180s
```

To use a model, run Ollama on your machine (`ollama pull qwen3`); the ConfigMap points at `host.docker.internal:11434`, which works with Docker Desktop.
Remove everything: `kind delete cluster --name atlas`.

`sh scripts/smoke_k8s.sh` does all of the above in a throwaway cluster with its own kubeconfig and checks the result; CI runs it.

## What is configured, and why

| Item | Setting | Why |
|---|---|---|
| api readiness | `/readyz` | the index and models are loaded; failing it only takes the pod out of the Service |
| api liveness | `/livez` | process answers; **checks no dependency**: restarting the API cannot fix Redis or the model |
| api startupProbe | `/readyz`, up to 5 min | the index build and a first model download take about a minute; liveness must not kill it meanwhile |
| rolling update | `maxUnavailable: 0, maxSurge: 1` | the old pod stays until the new one is ready |
| graceful shutdown | `preStop: sleep 5`, `--timeout-graceful-shutdown 95`, `terminationGracePeriodSeconds: 110` | an in-flight `/v1/ask` has a hard 90 s ceiling; give it time to finish instead of being killed |
| security | api runs as uid 10001, web as uid 1000, `allowPrivilegeEscalation: false`, all capabilities dropped | Redis and Qdrant use their images' default users; no `readOnlyRootFilesystem` (torch and the model cache write to disk) |
| PodDisruptionBudgets | `maxUnavailable: 1` | with **one** replica, `minAvailable: 1` would block node drains forever, so this allows a brief outage; change it to `minAvailable: 1` once 2 replicas are tested |
| Redis | no persistence | it is only a cache (Atlas also has an in-process cache); losing it costs speed, not data |
| model cache | `emptyDir` | the models download again whenever the api pod is recreated (a PVC would avoid that, at the cost of tying the pod to one node) |

## How the resources were chosen

Measured, not guessed: the compose stack was run with the real model and `loadtest/run.py` (6 cold asks at concurrency 1, 6 at 4, 12 warm, then 100 searches at
16-way concurrency), and `docker stats` was sampled during it (30 samples, every 15 to 20 seconds, so peaks shorter than that can be missed).

| Container | Idle / median | Peak seen | Chosen |
|---|---|---|---|
| api | about 0.83 GiB, near 0% CPU | 2.5 GiB; about 10 cores for a few seconds while torch reranked 16 searches at once | request 500m CPU / 1 Gi; limit 4 CPU / 3 Gi |
| web | 110 MiB | 113 MiB | 50m / 128 Mi; limit 384 Mi |
| redis | 15 MiB | 16 MiB | 20m / 32 Mi; limit 128 Mi |
| qdrant | 230 MiB | 238 MiB | 50m / 128 Mi; limit 512 Mi |

The memory limit is the measured peak plus about 20%. The CPU limit is a judgement: with no limit torch will use every core on the node, with 4 it
takes the search burst slower but cannot starve neighbours. **Re-measure on your own hardware**: the request sizes are for this laptop and this corpus.

## Replicas: not tested

The api is configured with **one** replica, and that is the only configuration tested. No HPA is included. Reading the code (not testing it), these things
are per pod and would differ between replicas: the in-process cache (L1), the circuit-breaker state of each documentation source, the in-memory trace buffer
behind `/v1/traces` and `/v1/metrics` (each pod shows only its own requests), and single-flight de-duplication of identical in-flight questions. Shared
through Redis (L2): cached answers, gate scores and retrieval results. Prometheus series are per pod and must be summed. Throughput is bounded by the
language model, not by the api pods, so adding replicas would not speed up answers unless the model server scales too.

## Not tested here

`kind` itself could not be run in the environment this was written in, so the manifests were validated by rendering (`kubectl kustomize`) and schema checking
(`kubeconform -strict`, Kubernetes 1.34), and the full deploy is exercised by the `kubernetes` CI job (`scripts/smoke_k8s.sh`). The Ingress path
(ingress-nginx) is not part of that smoke test.
