# Incident drill: what happened when things were broken on purpose

Run with `scripts/drill.py` against the local compose stack (`--profile observability`) on one Windows laptop, real Ollama model (qwen3), 2026-12-19.
Times are local clock (`HH:MM:SS`). Everything below is copied from the script's own timestamped log, not reconstructed. Alert timings include Prometheus'
15 s scrape and evaluation interval. The runbook for each alert is `docs/RUNBOOK.md`.

## Summary

| Injected failure | Did Atlas keep working? | Alert | Time to fire | Recovery |
|---|---|---|---|---|
| Redis stopped | **Yes**, all requests 200 and not degraded | `AtlasUpstreamDown{source="redis"}` fired | 340 s after the stop | resolved 33 s after Redis restarted |
| Google Cloud docs unreachable | Google questions degraded with an honest warning in about 7 s; Azure questions unaffected | `AtlasUpstreamDown{source="gcp"}` fired | about 7 min after the block (about 2 min until 3 failures in a row at one question per ~35 s, then the 5-minute hold) | gauge back to 1 about 41 s after unblocking and one question |
| Overload (`loadtest/run.py`, 16 concurrent searches, 4 concurrent asks) | **Yes**, 0 errors in 132 requests | **none fired** (`AtlasDegradedRatioHigh` stayed *pending*) | n/a | n/a |

The error-rate alert was **not** exercised: Atlas degrades instead of returning 5xx, so there was no honest way to make it fire without breaking the code. It is covered
by the `promtool` unit tests only. `AtlasAskLatencyHigh` and `AtlasTargetDown` were also not fired in the drill (see below).

## Phase 1: Redis stopped

```
[18:08:13] baseline: redis up=1.0, alerts=none
[18:08:14] redis stopped
[18:08:43]   alerts now: {'AtlasUpstreamDown[redis]': 'pending'}     <- gauge went to 0 within one scrape; the 5-minute hold started
[18:13:54]   alerts now: {'AtlasUpstreamDown[redis]': 'firing'}
[18:13:59] redis up gauge=0.0; AtlasUpstreamDown[redis] fired after 340 s
[18:14:17] a question while Redis is down: status 200, 18.5 s, degraded False, no warnings
[18:14:18] redis started again
[18:14:52] alert resolved after 33 s; redis up=1.0
```

Throughout the 5 minutes a question was asked every ~45 s: every one returned 200 with a normal, non-degraded answer. Atlas keeps an in-process cache in front of Redis and computes
on a miss, so losing Redis cost speed and the shared cache, not availability. **The consequence for operations: a Redis outage is invisible to users, so the alert is the only signal.**

## Phase 2: Google Cloud documentation unreachable

How it is injected: the API container is recreated with a dead HTTP proxy for everything except the hosts in `NO_PROXY` (`ops/drill/block-gcp.yml`).

**First attempt, and what went wrong with the drill itself.** The first version of the block did not exempt `huggingface.co`. With Google blocked, an unrelated *Azure* question
then took 60.8 s and degraded with `sdk expert timed out after 60s`, and I reproduced it twice outside the drill (60.9 s and 60.9 s, against 12.6 s and 27.2 s before the block).
It looked like one blocked source taking down another. It was not: the dead proxy was also catching calls to the Hugging Face Hub, which the retrieval models make. Exempting those
hosts made the same questions take 9.6 s and 5.8 s. **This was a flaw in my fault injection, not a finding about Atlas.** One thing it does show is that Atlas makes outbound calls to the
Hub while serving requests, which is worth knowing if you ever run it with an egress allow-list.

**Clean run** (second run of the phase):

```
[18:42:30] api recreated (exit 0)                         <- block in place
[18:44:34]   alerts now: {'AtlasUpstreamDown[gcp]': 'pending'}
[18:46:26]   alerts now: {'AtlasDegradedRatioHigh': 'pending', 'AtlasUpstreamDown[gcp]': 'pending'}
[18:49:32]   alerts now: {'AtlasDegradedRatioHigh': 'pending', 'AtlasUpstreamDown[gcp]': 'firing'}
[18:49:33] gcp up gauge=0.0, errors=12.0; fired after 418 s
[18:49:58] an Azure question while Google is blocked: status 200, 25.7 s, degraded False, no warnings
[18:49:59] azure up=1.0, aws up=1.0
[18:50:11] api recreated without the block
[18:50:51] recovered after 41 s
```

All 12 Google questions during the block returned 200 in 6.4 to 8.3 s, `degraded: true`, with the warnings `Google Cloud documentation could not be reached` and
`No expert produced a usable answer`. Only Google was affected: Azure and AWS stayed at `up=1`. The gauge only moves with traffic (it needs 3 failures in a row), so the
alert depends on someone asking Google questions: with no Google traffic a blocked Google would not alert. `AtlasDegradedRatioHigh` went *pending* because the only traffic in this
drill was Google questions, so 100% of answers were degraded; it would have fired at the 10-minute mark.

## Phase 3: overload

`loadtest/run.py --ask-n 16` against the stack (log line from the run, abbreviated):

```
ask-cold-c1  n=8  c=1   0.15 rps  p50=7980 ms   p95=9931 ms    err=0
ask-cold-c4  n=8  c=4   0.20 rps  p50=18398 ms  p95=21845 ms   err=0
ask-warm-c4  n=16 c=4   5.59 rps  p50=22 ms     p95=2800 ms    err=0      <- served from the caches
search-warm  n=100 c=16 3.52 rps  p50=13.8 ms ...                err=0
peak in-flight requests seen: 16.0     alerts at the end: AtlasDegradedRatioHigh pending
```

Nothing failed and no alert fired. **This did not overload the system enough to breach the 30 s latency target**, so `AtlasAskLatencyHigh` was not demonstrated: the load test ends in about two
minutes, and the alert needs a 5-minute p95 above 30 s held for 10 minutes. Making it fire honestly needs a sustained load, which this drill does not generate. The in-flight gauge did show the 16-way
search burst. The leftover `AtlasDegradedRatioHigh: pending` was the Google phase's degraded answers still inside the 10-minute window.

Latency numbers vary a lot between runs on this setup. An earlier run through the same container image measured cold ask p95 of **48.8 s at concurrency 1** (6 requests; the prompted gate took 20 s at p95 because
the image has no LoRA adapter and the model was cold), against 9.9 s here and 24.6 s in the committed `loadtest/results.json`. With 6 to 16 requests per scenario, treat any of these as an order of magnitude.

## What did not work or surprised us

1. **My first Google block over-blocked** (above): it produced a convincing but false "cascading failure" until I reproduced it outside the drill.
2. **A Redis outage is silent to users**, so only the alert tells you, and it takes 5+ minutes by design.
3. **The upstream gauge is traffic-driven** for documentation sources. A blocked source with no traffic does not alert.
4. **Three alerts were not fired by the drill**: error rate (Atlas does not 5xx on purpose), latency (the load was too short) and target-down (not injected). They are covered only by the `promtool` unit tests.
5. The drill measures this laptop with one model and small samples. It shows the mechanisms work; it does not prove the thresholds are right for any other environment.
