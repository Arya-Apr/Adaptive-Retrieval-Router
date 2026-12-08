import {Fragment} from "react";

export const EXPERTS = {
  sdk: {label: "SDK expert", blurb: "Installed azure-* packages: hybrid retrieval and symbol inspection"},
  live: {label: "Live docs expert", blurb: "Current Microsoft Learn pages, fetched over MCP"},
  synthesis: {label: "Synthesis expert", blurb: "Compares the SDK and the live docs"},
};
export const SOURCES = {"azure-sdk": "Installed SDK", "microsoft-learn": "Microsoft Learn"};
// Gate thresholds mirror the backend defaults (GATE_NONE_THRESHOLD, GATE_SECOND_THRESHOLD) and the judge's LOW_CONFIDENCE.
export const GATE_NONE = 0.3, GATE_SECOND = 0.5, LOW_CONFIDENCE = 0.35;

export const pct = (v) => Math.round((v || 0) * 100);
export const ms = (v) => (v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`);

export function band(c) {
  if (c < LOW_CONFIDENCE) return {key: "low", label: "Low confidence"};
  if (c < 0.7) return {key: "mid", label: "Moderate confidence"};
  return {key: "high", label: "High confidence"};
}

/** Only http(s) links are rendered as links; anything else (symbol paths, odd schemes) stays plain text. */
export function safeUrl(u) {
  try {
    const x = new URL(u);
    return x.protocol === "https:" || x.protocol === "http:" ? x.href : null;
  } catch {
    return null;
  }
}

/** Render text with [n] markers turned into links to the matching citation. Markers naming no citation stay as text. */
export function Cited({text, citations, prefix}) {
  const known = new Set(citations.map((c) => c.id));
  return text.split(/(\[\d+\])/g).map((part, i) => {
    const m = part.match(/^\[(\d+)\]$/);
    if (m && known.has(+m[1])) {
      return <a key={i} className="cite" href={`#${prefix}-${m[1]}`} aria-label={`Source ${m[1]}`}>{m[1]}</a>;
    }
    return <Fragment key={i}>{part}</Fragment>;
  });
}

export function Meter({value, label, tone = "accent", marks = []}) {
  return (
    <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct(value)} aria-label={label}>
      <span className={`fill ${tone}`} style={{"--v": Math.max(0, Math.min(1, value))}} />
      {marks.map((m) => <i key={m} className="mark" style={{left: `${m * 100}%`}} aria-hidden="true" />)}
    </div>
  );
}
