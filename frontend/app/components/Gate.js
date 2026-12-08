import {EXPERTS, GATE_NONE, GATE_SECOND, Meter, pct} from "./lib";

const METHODS = {
  finetuned: "Fine-tuned LoRA gate",
  llm: "Prompted LLM gate",
  heuristic: "Heuristic gate (fallback)",
};

export default function Gate({gate}) {
  const none = gate.executed.length === 0;
  return (
    <section className="panel" aria-labelledby="gate-h">
      <header className="panel-head">
        <h3 id="gate-h">Routing</h3>
        <p className="chips">
          <span className="chip">{METHODS[gate.method] || gate.method}</span>
          {gate.cached && <span className="chip good">cached decision</span>}
          <span className="chip mono">{Math.round(gate.latency_ms)} ms</span>
        </p>
      </header>
      <ul className="gate-list">
        {Object.keys(EXPERTS).map((name) => {
          const score = gate.scores[name] ?? 0;
          const picked = gate.selected.includes(name);
          const pulled = !picked && gate.executed.includes(name);
          const state = picked ? "Activated" : pulled ? "Pulled in by synthesis" : "Not activated";
          return (
            <li key={name} className={picked || pulled ? "on" : "off"}>
              <span className="gate-name">{EXPERTS[name].label}</span>
              <Meter value={score} label={`${EXPERTS[name].label} gate score`} tone={picked || pulled ? "accent" : "quiet"} marks={[GATE_NONE, GATE_SECOND]} />
              <span className="gate-score mono">{pct(score)}%</span>
              <span className={`state ${picked || pulled ? "yes" : "no"}`}>{state}</span>
            </li>
          );
        })}
      </ul>
      <p className="note">
        {none
          ? `No expert scored at least ${pct(GATE_NONE)}%, so none ran; this looked like small talk, not a question.`
          : `The best-scoring expert always runs once it clears ${pct(GATE_NONE)}%; a second joins when it reaches ${pct(GATE_SECOND)}% (ticks on the bars). Synthesis pulls in both source experts.`}
      </p>
      {gate.warnings.map((w) => <p key={w} className="warn" role="note">{w}</p>)}
    </section>
  );
}
