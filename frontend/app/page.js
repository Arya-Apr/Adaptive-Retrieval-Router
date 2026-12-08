"use client";
import {useCallback, useEffect, useRef, useState} from "react";
import {AskResult, SearchResult} from "./components/Results";

const EXAMPLES = [
  ["SDK", "How do I download a blob to a stream with the Python SDK?"],
  ["Live docs", "What are the latest Azure storage redundancy options?"],
  ["Comparison", "Compare the Python SDK's credential classes with current Azure authentication guidance"],
  ["Small talk", "hey, how is it going?"],
];

function useElapsed(running) {
  const [s, setS] = useState(0);
  useEffect(() => {
    if (!running) return;
    const start = Date.now();
    setS(0);
    const t = setInterval(() => setS(Math.floor((Date.now() - start) / 1000)), 500);
    return () => clearInterval(t);
  }, [running]);
  return s;
}

export default function Page() {
  const [mode, setMode] = useState("ask");
  const [query, setQuery] = useState("");
  const [state, setState] = useState({phase: "idle"}); // idle | running | done | error
  const [system, setSystem] = useState(null);
  const abort = useRef(null);
  const heading = useRef(null);
  const elapsed = useElapsed(state.phase === "running");

  useEffect(() => {
    fetch("/api/health").then((r) => (r.ok ? r.json() : null)).then(setSystem).catch(() => setSystem(null));
  }, []);

  // Move focus to the result when it arrives so keyboard and screen-reader users land on it.
  useEffect(() => {
    if (state.phase === "done") heading.current?.focus({preventScroll: false});
  }, [state.phase, state.data]);

  const run = useCallback(async (q, m) => {
    abort.current?.abort();
    const controller = (abort.current = new AbortController());
    setState({phase: "running", mode: m, query: q});
    try {
      const res = await fetch(m === "ask" ? "/api/ask" : "/api/search", {
        method: "POST", headers: {"Content-Type": "application/json"}, signal: controller.signal,
        body: JSON.stringify({query: q, user_id: "web"}),
      });
      if (!res.ok) {
        throw new Error(res.status === 422 ? "That question was rejected (it must be 2 to 2000 characters)." : `The router answered with an error (${res.status}).`);
      }
      const data = await res.json();
      setState({phase: "done", mode: m, query: q, data, trace: null});
      if (m === "ask") {
        fetch(`/api/traces/${data.request_id}`).then((r) => (r.ok ? r.json() : null)).then((trace) => {
          if (trace && !controller.signal.aborted) setState((s) => (s.data === data ? {...s, trace} : s));
        }).catch(() => {});
      }
    } catch (e) {
      if (e.name === "AbortError") return;
      setState({phase: "error", message: e instanceof TypeError ? "Could not reach the router API. Is the backend running?" : e.message});
    }
  }, []);

  const submit = (e) => {
    e.preventDefault();
    if (query.trim().length >= 2) run(query.trim(), mode);
  };
  const cancel = () => {
    abort.current?.abort();
    setState({phase: "idle"});
  };
  const running = state.phase === "running";
  const retrieval = system?.retrieval;
  const strategy = !system ? null : retrieval?.dense_ready === false ? "bm25 only (vector index unavailable)" : retrieval?.strategy?.replace("_", " + ");

  return (
    <div className="shell">
      <header className="top">
        <div className="brand"><span className="logo" aria-hidden="true">A</span><span><strong>Atlas</strong><small>Adaptive Retrieval Router</small></span></div>
        <p className="chips" aria-label="Backend status">
          {system ? (
            <>
              <span className="chip good"><i className="dot" aria-hidden="true" />online</span>
              <span className="chip" title="How retrieval finds candidates">retrieval: {strategy}</span>
              <span className="chip" title="Which model scores the experts">gate: {system.agents?.gate}</span>
              <span className="chip" title="Model used by the expert agents">{system.agents?.llm ? `agent model: ${system.agents.llm}` : "agents: no LLM"}</span>
            </>
          ) : (
            <span className="chip bad"><i className="dot" aria-hidden="true" />backend not reachable</span>
          )}
        </p>
      </header>

      <main id="main">
        <section className="intro">
          <h1>Ask about Azure.<br /><em>See how it was answered.</em></h1>
          <p>Questions are routed to expert agents that search the Azure SDK installed here and the live Microsoft Learn docs. Every answer shows which experts ran, what they cited, and how sure they are.</p>
        </section>

        <form className="composer" onSubmit={submit}>
          <div className="modes" role="radiogroup" aria-label="Mode">
            {[["ask", "Ask the experts"], ["search", "Classic search"]].map(([k, label]) => (
              <label key={k} className={mode === k ? "sel" : ""}>
                <input type="radio" name="mode" value={k} checked={mode === k} onChange={() => setMode(k)} />{label}
              </label>
            ))}
          </div>
          <label htmlFor="q" className="sr">Your question</label>
          <div className="row">
            <textarea id="q" rows={2} value={query} placeholder="e.g. Why does upload_blob raise ResourceExistsError?" maxLength={2000}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit(e); }} />
            {running ? <button type="button" className="btn ghost" onClick={cancel}>Cancel</button>
              : <button type="submit" className="btn" disabled={query.trim().length < 2}>{mode === "ask" ? "Ask" : "Search"}</button>}
          </div>
          <div className="examples">
            <span className="muted">Try</span>
            {EXAMPLES.map(([label, text]) => (
              <button type="button" key={label} className="pill" disabled={running} onClick={() => { setQuery(text); run(text, mode); }}>{label}</button>
            ))}
            <span className="muted hint">Ctrl + Enter to send</span>
          </div>
        </form>

        <div aria-live="polite" aria-atomic="true" className="sr">
          {running && "Working on your question."}{state.phase === "done" && "Answer ready."}{state.phase === "error" && state.message}
        </div>

        {running && (
          <div className="working" aria-hidden="true">
            <div className="stages">
              {(state.mode === "ask" ? ["Routing", "Experts at work", "Judging"] : ["Routing", "Retrieving"]).map((s, i) => <span key={s} style={{"--i": i}}>{s}</span>)}
            </div>
            <div className="skeleton"><span /><span /><span /></div>
            <p className="muted">{elapsed}s elapsed{state.mode === "ask" && " · the experts run on a local model and usually take 10 to 25 seconds"}</p>
          </div>
        )}
        {state.phase === "error" && (
          <div className="error" role="alert">
            <p>{state.message}</p>
            <button className="btn ghost" onClick={() => run(query.trim(), mode)} disabled={query.trim().length < 2}>Try again</button>
          </div>
        )}
        {state.phase === "done" && (state.mode === "ask"
          ? <AskResult data={state.data} trace={state.trace} headingRef={heading} />
          : <SearchResult data={state.data} headingRef={heading} />)}
      </main>
      <footer>Answers cite only evidence the tools returned. Confidence is a heuristic, not a calibrated probability.</footer>
    </div>
  );
}
