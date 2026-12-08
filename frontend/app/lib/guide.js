import {GATE_NONE, GATE_SECOND} from "./format";

const ORDER = ["sdk", "live", "synthesis"];

/**
 * Port of `select_experts` in src/adaptive_router/agents/gating.py (same thresholds as settings.gate_none_threshold and gate_second_threshold):
 * the top expert runs if it scores at least 30%; synthesis runs alone (it pulls in the other two itself); otherwise the best of
 * SDK/live is the runner-up and joins when it scores at least 50%.
 */
export function selectExperts(scores, none = GATE_NONE, second = GATE_SECOND) {
  const ranked = [...ORDER].sort((a, b) => (scores[b] ?? 0) - (scores[a] ?? 0) || ORDER.indexOf(a) - ORDER.indexOf(b));
  const top = ranked[0];
  if ((scores[top] ?? 0) < none) return {selected: [], top, other: null, why: "none"};
  if (top === "synthesis") return {selected: ["synthesis"], top, other: null, why: "synthesis"};
  const other = ranked.slice(1).find((e) => e !== "synthesis");
  const both = (scores[other] ?? 0) >= second;
  return {selected: both ? [top, other] : [top], top, other, why: both ? "both" : "single"};
}

/** Human wording of whatever the backend's /health reports, for each of the five things the old header chips showed. */
export function liveValues(health) {
  if (health === undefined) return {status: "Connecting", clouds: "…", retrieval: "…", gate: "…", speed: "…", cache: "…", online: false};
  if (health === null) return {status: "Offline", clouds: "unknown", retrieval: "unknown", gate: "unknown", speed: "unknown", cache: "unknown", online: false};
  const r = health.retrieval || {};
  const strategy = r.dense_ready === false ? "BM25 only" : {hybrid_rerank: "Hybrid + rerank", hybrid: "Hybrid", dense: "Vector only", bm25: "BM25 only"}[r.strategy] || r.strategy;
  const gate = {finetuned: "Fine-tuned", llm: "Prompted model", heuristic: "Rules"}[health.agents?.gate] || health.agents?.gate || "unknown";
  const c = health.cache || {};
  return {
    status: "Online", online: true, retrieval: strategy, gate,
    clouds: health.docs ? `${health.docs.filter((d) => d.available).length} of ${health.docs.length} clouds ready` : "unknown",
    speed: c.fast_path ? "Fast path" : "Tool loops",
    cache: c.enabled === false ? "Off" : c.redis ? "L1 + Redis" : "L1 only",
    docs: health.indexed_entries,
  };
}

export const GLOSSARY = [
  ["Mixture of experts (MoE)", "Several specialised workers plus a router that picks which to use. Here the experts are agents (SDK, live docs, synthesis), not neural-network layers."],
  ["Gate", "The router in a mixture of experts. It scores every expert for your question; only the high scorers do any work."],
  ["LoRA", "Low-Rank Adaptation: a way to fine-tune a model by training a few small extra weight matrices instead of the whole model. Cheap to train and tiny to store."],
  ["BM25", "A classic keyword-ranking formula. It rewards documents that contain your rare words many times, so it is excellent for exact names like a class or method."],
  ["Dense vectors (embeddings)", "Text turned into a list of numbers so that similar meanings land close together. Finds a match even when the words differ."],
  ["RRF (reciprocal rank fusion)", "A way to merge two ranked lists: each item earns 1 / (60 + rank) from every list that contains it. Items ranked well by both rise to the top, and no score scaling is needed."],
  ["Reranker (cross-encoder)", "A model that reads the question and one candidate together and scores how well they match. Slower than the first-pass search, so it only sees the shortlist."],
  ["MCP", "Model Context Protocol: a standard way for a model to call tools. Here it is how the official documentation servers of Microsoft (Azure), Amazon (AWS) and Google (Google Cloud) are searched and their pages read."],
  ["Comparator", "A second agent that shows how the same job is done on the other clouds: for a question about Amazon SQS it adds a card for Azure Service Bus and one for Google Pub/Sub, each written from that cloud's own documentation."],
  ["Smart router", "The step that decides which cloud's documentation a question needs: one cloud, a comparison of several, all of them when none is named, or the ones you picked."],
  ["Token", "A chunk of text (roughly three quarters of a word) that a language model reads or writes. Fewer tokens means a faster answer."],
  ["TTL", "Time to live: how long a cached entry is kept before it is thrown away and recomputed."],
  ["Single-flight", "If the same question arrives twice at once, only one computation runs and both callers get its result."],
  ["Circuit breaker", "After a few failures in a row, stop calling a broken service for a short while instead of waiting for it to time out every time."],
  ["Degraded answer", "A fallback result (for example plain keyword hits) returned when the full pipeline could not finish. It is flagged on screen and never cached."],
];

export const JOURNEY = [
  {id: "ask", short: "Send", title: "Your question leaves the browser", uses: ["status"], body: "The page sends it to /api/ask, and Next.js forwards that to the backend on port 8000. The status pill is the result of a health check on that same connection."},
  {id: "understand", short: "Understand", title: "Understand", uses: [], body: "A fast, rule-based step (no model) cleans the text, repairs typos in cloud and service names, works out the intent (learn, compare, troubleshoot…), spots which clouds the wording points at (a name like AWS, a service like S3 or BigQuery, a code name like boto3), picks out code symbols, and rewrites the question into a focused search query."},
  {id: "cache", short: "Remember?", title: "Check memory first", uses: ["cache"], body: "If this exact question, asked of this exact system version, was answered recently, the stored answer is returned straight away: from L1 in microseconds, or from Redis in a fraction of a millisecond. Nothing below runs."},
  {id: "gate", short: "Route", title: "The gate chooses experts", uses: ["gate"], body: "A small fine-tuned model scores the SDK, live-docs and synthesis experts. Only the top one runs, plus a runner-up if it clears 50%. If nothing clears 30%, no expert runs."},
  {id: "retrieve", short: "Retrieve", title: "Experts gather evidence", uses: ["retrieval"], body: "The SDK expert searches the installed Azure SDK reference with hybrid search and a reranker, then checks that every symbol it may cite really exists. The live-docs expert searches the documentation of each cloud the router chose (Microsoft Learn, AWS, Google Cloud) in parallel and reads the best page of each."},
  {id: "write", short: "Write", title: "One model call per expert", uses: ["speed"], body: "With the evidence in hand, each expert makes a single capped call to the language model to write its part. In the older mode the model would have driven the search itself over three to five calls."},
  {id: "judge", short: "Judge", title: "Judge, cite, and remember", uses: ["cache"], body: "The answers are combined, citations are limited to evidence the tools actually returned, and a confidence is computed. If the answer is complete and confident it is stored, so asking again is instant."},
];
