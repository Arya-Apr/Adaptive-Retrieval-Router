import {Cited, Meter, SOURCES, band, pct, safeUrl} from "./lib";
import Gate from "./Gate";
import ExpertCard from "./ExpertCard";
import Latency from "./Latency";

export function AskResult({data, trace, headingRef}) {
  const b = band(data.confidence);
  const quiet = data.experts.length === 0;
  return (
    <div className="result">
      <section className="panel hero" aria-labelledby="ans-h">
        <header className="panel-head">
          <h2 id="ans-h" ref={headingRef} tabIndex={-1}>Answer</h2>
          {!quiet && (
            <p className="chips">
              <span className={`chip ${b.key === "low" ? "bad" : b.key === "mid" ? "warn" : "good"}`}>{pct(data.confidence)}% · {b.label}</span>
              {data.degraded && <span className="chip warn">degraded</span>}
            </p>
          )}
        </header>
        {!quiet && <Meter value={data.confidence} label="Overall confidence" tone={b.key} />}
        <p className="answer-text big"><Cited text={data.answer} citations={data.citations} prefix="g" /></p>
        {b.key === "low" && !quiet && <p className="warn" role="note">Treat this answer with caution: the evidence behind it was thin or contradictory.</p>}
        {data.warnings.map((w) => <p key={w} className="warn" role="note">{w}</p>)}
        {data.citations.length > 0 && (
          <>
            <h3 className="sub">Sources</h3>
            <ol className="cites">
              {data.citations.map((c) => {
                const href = safeUrl(c.url);
                return (
                  <li key={c.id} id={`g-${c.id}`}>
                    <span className="num">{c.id}</span>
                    <span>
                      {href ? <a href={href} target="_blank" rel="noreferrer">{c.title}</a> : <span>{c.title}</span>}
                      <span className="muted"> · {SOURCES[c.source] || c.source} · found by the {c.expert} expert</span>
                      {c.snippet && <span className="snippet">{c.snippet}</span>}
                    </span>
                  </li>
                );
              })}
            </ol>
          </>
        )}
      </section>
      <div className="grid">
        <Gate gate={data.gate} />
        <Latency timings={data.timings_ms} trace={trace} />
      </div>
      {data.experts.length > 0 && (
        <section aria-labelledby="exp-h">
          <h3 id="exp-h" className="sub spaced">What each expert found</h3>
          <div className="experts">{data.experts.map((e, i) => <ExpertCard key={e.expert} expert={e} index={i} />)}</div>
        </section>
      )}
    </div>
  );
}

export function SearchResult({data, headingRef}) {
  return (
    <div className="result">
      <section className="panel hero" aria-labelledby="sr-h">
        <header className="panel-head">
          <h2 id="sr-h" ref={headingRef} tabIndex={-1}>{data.results.length} results</h2>
          <p className="chips">
            <span className="chip">route: {data.decision.route}</span>
            {data.cache_hit && <span className="chip good">cached route</span>}
            <span className="chip mono">retrieval confidence {pct(data.retrieval_confidence)}%</span>
          </p>
        </header>
        <p className="note">{data.decision.reasoning}</p>
        {data.warnings.map((w) => <p key={w} className="warn" role="note">{w}</p>)}
        <ol className="hits">
          {data.results.map((r, i) => {
            const href = r.url && safeUrl(r.url);
            return (
              <li key={r.document_id} style={{"--i": i}}>
                <p className="mono muted">{SOURCES[r.source] || r.source} · {r.retrieval_method}{r.metadata?.version ? ` · ${r.metadata.version}` : ""}</p>
                <h3>{href ? <a href={href} target="_blank" rel="noreferrer">{r.title}</a> : r.title}</h3>
                <p>{r.snippet}</p>
              </li>
            );
          })}
        </ol>
      </section>
    </div>
  );
}
