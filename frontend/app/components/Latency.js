import {ms} from "./lib";

const STAGES = [
  ["gate", "Gate", "var(--c1)"],
  ["experts", "Experts (parallel)", "var(--c2)"],
  ["synthesis", "Synthesis", "var(--c3)"],
  ["judge", "Judge", "var(--c4)"],
];

export default function Latency({timings, trace}) {
  const total = timings.total || 1;
  const rows = STAGES.filter(([k]) => timings[k] != null);
  const slowest = rows.reduce((a, r) => (timings[r[0]] > (timings[a?.[0]] ?? -1) ? r : a), null);
  return (
    <section className="panel" aria-labelledby="lat-h">
      <header className="panel-head">
        <h3 id="lat-h">Where the time went</h3>
        <p className="chips"><span className="chip mono">total {ms(timings.total)}</span></p>
      </header>
      <div className="stack" role="img" aria-label={rows.map(([k, l]) => `${l} ${ms(timings[k])}`).join(", ")}>
        {rows.map(([k, , color], i) => (
          <span key={k} style={{"--w": Math.max(timings[k] / total, 0.004), "--c": color, "--i": i}} />
        ))}
      </div>
      <table className="lat-table">
        <caption className="sr">Stage latency</caption>
        <tbody>
          {rows.map(([k, label, color]) => (
            <tr key={k}>
              <th scope="row"><i className="swatch" style={{background: color}} aria-hidden="true" />{label}</th>
              <td className="mono">{ms(timings[k])}</td>
              <td className="mono muted">{Math.round((timings[k] / total) * 100)}%</td>
            </tr>
          ))}
        </tbody>
      </table>
      {slowest && <p className="note">Slowest stage: <b>{slowest[1].replace(" (parallel)", "")}</b>. The experts' time is mostly the local model.</p>}
      {trace && (
        <dl className="facts">
          <div><dt>Model calls</dt><dd className="mono">{trace.llm_calls}</dd></div>
          <div><dt>Tokens in / out</dt><dd className="mono">{trace.prompt_tokens.toLocaleString()} / {trace.completion_tokens.toLocaleString()}</dd></div>
          <div><dt>Model time</dt><dd className="mono">{trace.llm_seconds} s</dd></div>
          <div><dt>Cost</dt><dd className="mono">{trace.cost_usd === 0 ? "$0 (local model)" : `$${trace.cost_usd}`}</dd></div>
        </dl>
      )}
    </section>
  );
}
