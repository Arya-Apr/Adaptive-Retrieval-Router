import {Cited, EXPERTS, Meter, SOURCES, band, ms, pct, safeUrl} from "./lib";

const STATUS = {ok: "Completed", degraded: "Completed, degraded", timeout: "Timed out", error: "Failed"};

function Steps({steps}) {
  if (!steps.length) return null;
  const llm = steps.filter((s) => s.kind === "llm").reduce((a, s) => a + s.ms, 0);
  const tool = steps.filter((s) => s.kind === "tool").reduce((a, s) => a + s.ms, 0);
  return (
    <details className="steps">
      <summary>
        {steps.length} steps <span className="mono muted">· model {ms(llm)} · tools {ms(tool)}</span>
      </summary>
      <ol>
        {steps.map((s, i) => (
          <li key={i}>
            <span className={`kind ${s.kind}`}>{s.kind === "llm" ? "model" : "tool"}</span>
            <span className="mono">{s.name}</span>
            {s.detail && <span className="detail">{s.detail}</span>}
            <span className="mono muted">{ms(s.ms)}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}

export default function ExpertCard({expert, index}) {
  const meta = EXPERTS[expert.expert] || {label: expert.expert, blurb: ""};
  const b = band(expert.confidence);
  const failed = expert.status === "timeout" || expert.status === "error";
  const prefix = `x-${expert.expert}`;
  return (
    <article className={`expert ${failed ? "failed" : ""}`} style={{"--i": index}} aria-labelledby={`${prefix}-h`}>
      <header>
        <h4 id={`${prefix}-h`}>{meta.label}</h4>
        <p className="chips">
          <span className={`chip ${failed ? "bad" : expert.status === "degraded" ? "warn" : "good"}`}>{STATUS[expert.status] || expert.status}</span>
          {expert.mode === "deterministic" && <span className="chip" title="The model was unavailable; this answer was built directly from tool results">no-LLM mode</span>}
          <span className="chip mono">{ms(expert.latency_ms)}</span>
        </p>
      </header>
      <p className="blurb">{meta.blurb}</p>
      {expert.answer ? (
        <>
          <div className="conf">
            <Meter value={expert.confidence} label={`${meta.label} confidence`} tone={b.key} />
            <span className={`conf-label ${b.key}`}>{pct(expert.confidence)}% · {b.label}</span>
          </div>
          <p className="answer-text"><Cited text={expert.answer} citations={expert.citations} prefix={prefix} /></p>
        </>
      ) : (
        <p className="muted">{failed ? "This expert produced no answer." : "No answer."}</p>
      )}
      {expert.warnings.map((w) => <p key={w} className="warn" role="note">{w}</p>)}
      {expert.citations.length > 0 && (
        <ol className="cites" aria-label={`${meta.label} sources`}>
          {expert.citations.map((c) => {
            const href = safeUrl(c.url);
            return (
              <li key={c.id} id={`${prefix}-${c.id}`}>
                <span className="num">{c.id}</span>
                <span>
                  {href ? <a href={href} target="_blank" rel="noreferrer">{c.title}</a> : <span>{c.title}</span>}
                  <span className="muted"> · {SOURCES[c.source] || c.source}{c.score != null && ` · relevance ${pct(c.score)}%`}</span>
                </span>
              </li>
            );
          })}
        </ol>
      )}
      <Steps steps={expert.steps} />
    </article>
  );
}
