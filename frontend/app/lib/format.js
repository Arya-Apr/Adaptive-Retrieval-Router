export const EXPERTS = {
  sdk: {label: "SDK expert", blurb: "Installed azure-* packages: hybrid retrieval, then symbol verification", color: "#6f7cff"},
  live: {label: "Live docs expert", blurb: "Current Microsoft Learn pages, searched and read over MCP", color: "#2dd4a8"},
  synthesis: {label: "Synthesis expert", blurb: "Compares what the SDK has with what the docs say", color: "#ffb454"},
};
export const SOURCES = {"azure-sdk": "Installed SDK", "microsoft-learn": "Microsoft Learn"};
export const GATE_NONE = 0.3, GATE_SECOND = 0.5, LOW_CONFIDENCE = 0.35;
export const INTENTS = {
  learn: ["Learning path", "Wants a starting point"], compare: ["Comparison", "Compares options or SDK vs docs"],
  troubleshoot: ["Troubleshooting", "Hit an error or problem"], latest: ["Current info", "Wants up-to-date facts"],
  howto: ["How-to", "Wants steps or an example"], reference: ["API reference", "Asks about a symbol"],
  lookup: ["Lookup", "General question"], chitchat: ["Small talk", "Not a question"],
};
export const pct = (v) => Math.round((v || 0) * 100);
export const ms = (v) => (v == null ? "n/a" : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`);
export function band(c) {
  if (c < LOW_CONFIDENCE) return {key: "low", label: "Low confidence", color: "#ff6b6b"};
  if (c < 0.7) return {key: "mid", label: "Moderate confidence", color: "#ffb454"};
  return {key: "high", label: "High confidence", color: "#2dd4a8"};
}
export function safeUrl(u) {
  try { const x = new URL(u); return x.protocol === "https:" || x.protocol === "http:" ? x.href : null; } catch { return null; }
}
export function followUps(u) {
  if (!u || u.intent === "chitchat") return [];
  const t = u.topics?.[0];
  if (t) return [`What does ${t} cost and what are its limits?`, `Show me a Python quickstart for ${t}`, `What are the latest changes to ${t}?`];
  if (u.symbols?.length) return [`Show an example using ${u.symbols[0]}`, `What are common errors with ${u.symbols[0]}?`];
  return [];
}
