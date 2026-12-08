"use client";
import {useEffect, useRef, useState} from "react";
import {AnimatePresence, motion} from "framer-motion";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Paper from "@mui/material/Paper";
import Slider from "@mui/material/Slider";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import ChevronRight from "@mui/icons-material/ChevronRightRounded";
import Replay from "@mui/icons-material/ReplayRounded";
import {CountUp, EASE, InView, Segmented, useReduce} from "../motion";
import {EXPERTS, GATE_NONE, GATE_SECOND, PROVIDERS, ROUTE_MODES, pct} from "../../lib/format";
import {selectExperts} from "../../lib/guide";

const BLUE = "#6f7cff", GREEN = "#2dd4a8", AMBER = "#ffb454", RED = "#ff6b6b";

export function Panel({title, hint, children, sx}) {
  return (
    <Paper variant="outlined" sx={{p: {xs: 2, md: 3}, borderRadius: "20px", minWidth: 0, ...sx}}>
      {title && <Typography variant="overline" color="text.secondary" sx={{display: "block", lineHeight: 1.4, mb: hint ? 0.25 : 1.5}}>{title}</Typography>}
      {hint && <Typography variant="caption" color="text.secondary" sx={{display: "block", mb: 2}}>{hint}</Typography>}
      {children}
    </Paper>
  );
}

/* ---------------------------------------------------------------- status */
const STATUS_ROWS = [
  ["connecting", "Connecting", AMBER, "The first check is still in flight, or the page is retrying.", "Nothing is wrong yet. Questions can be typed meanwhile."],
  ["online", "Online", GREEN, "The backend answered GET /health and its search index is loaded.", "Everything below is available. The dot pulses while the connection is healthy."],
  ["offline", "Offline", RED, "The backend did not answer (not started, crashed, or the port is wrong).", "A banner appears, your question stays in the box, and the page keeps retrying and recovers by itself."],
];
export function StatusDemo({current}) {
  const now = current === "Online" ? "online" : current === "Offline" ? "offline" : "connecting";
  return (
    <Panel title="The three states" hint="The pill in the header is always one of these. The check repeats every 15 seconds.">
      <Stack spacing={1.2}>
        {STATUS_ROWS.map(([k, label, color, what, then]) => {
          const on = k === now;
          return (
            <Box key={k} sx={{display: "flex", gap: 1.75, p: 1.5, borderRadius: 3, border: 1, borderColor: on ? color : "divider", bgcolor: on ? `${color}14` : "transparent", transition: "border-color .4s, background-color .4s"}}>
              <Box sx={{display: "inline-flex", alignItems: "center", gap: 1, height: 28, px: 1.4, borderRadius: 999, border: 1, borderColor: "divider", bgcolor: "background.paper", flexShrink: 0, fontSize: 13, fontWeight: 650}}>
                <Box sx={{width: 9, height: 9, borderRadius: "50%", bgcolor: color}} />{label}
              </Box>
              <Box sx={{minWidth: 0}}>
                <Typography variant="body2" component="div" sx={{fontWeight: 650}}>{what}{on && <Chip size="small" color="primary" label="right now" sx={{ml: 1, height: 20}} />}</Typography>
                <Typography variant="body2" color="text.secondary">{then}</Typography>
              </Box>
            </Box>
          );
        })}
      </Stack>
    </Panel>
  );
}

/* ---------------------------------------------------------------- clouds */
const ROUTE_EXAMPLES = [
  ["How do I enable versioning on an S3 bucket?", "single", ["aws"], "S3 is a service only AWS has."],
  ["Create an Azure Function with a timer trigger", "single", ["azure"], "Azure is named, and it is the one cloud with an installed-SDK expert."],
  ["Compare Amazon S3 with Azure Blob Storage", "compare", ["azure", "aws"], "Two clouds named: each is searched for its own product."],
  ["What is a CDN?", "all", ["azure", "aws", "gcp"], "No cloud named: every available cloud is consulted."],
  ["What is the AWS equivalent of Azure Key Vault?", "all", ["azure", "aws", "gcp"], "“Equivalent” means look across clouds, even though two were named."],
  ["How do I partition a BigQuery table?", "single", ["gcp"], "BigQuery is a service only Google Cloud has."],
];
export function CloudsDemo({docs}) {
  const [i, setI] = useState(0);
  const status = Object.fromEntries((docs || []).map((d) => [d.id, d]));
  const [q, mode, ids, why] = ROUTE_EXAMPLES[i];
  return (
    <Stack spacing={2}>
      <Panel title="Documentation servers right now" hint="Live from the backend. Each cloud is read through its own official MCP server.">
        <Stack spacing={1}>
          {Object.entries(PROVIDERS).map(([id, p]) => {
            const s = status[id], ready = s?.available;
            return (
              <Box key={id} sx={{display: "flex", gap: 1.5, p: 1.25, borderRadius: 2.5, border: 1, borderColor: ready ? p.color : "divider", alignItems: "center"}}>
                <Chip size="small" label={p.label} sx={{fontWeight: 700, bgcolor: p.color + "33", flexShrink: 0}} />
                <Box sx={{minWidth: 0, flex: 1}}>
                  <Typography variant="body2" sx={{fontWeight: 650}}>{p.docs}</Typography>
                  <Typography variant="caption" color="text.secondary" sx={{overflowWrap: "anywhere"}}>{s ? (s.available ? `ready${s.avg_ms != null ? ` · ${s.avg_ms} ms average` : ""}` : s.note || "unavailable") : "waiting for the backend…"}</Typography>
                </Box>
                <Box sx={{width: 9, height: 9, borderRadius: "50%", bgcolor: ready ? GREEN : s ? AMBER : "text.disabled", flexShrink: 0}} aria-hidden="true" />
              </Box>
            );
          })}
        </Stack>
      </Panel>
      <Panel title="Try the router" hint="Pick a question to see which clouds it reads, and why.">
        <Stack spacing={0.8} role="radiogroup" aria-label="Example questions">
          {ROUTE_EXAMPLES.map(([text], k) => (
            <Box key={text} component="button" type="button" role="radio" aria-checked={k === i} onClick={() => setI(k)}
              sx={{textAlign: "left", font: "inherit", fontSize: 14, cursor: "pointer", p: 1.1, borderRadius: 2.5, color: "text.primary", bgcolor: k === i ? "action.selected" : "transparent", border: 1, borderColor: k === i ? "primary.main" : "divider", transition: "background-color .25s, border-color .25s"}}>{text}</Box>
          ))}
        </Stack>
        <Box sx={{mt: 2, p: 1.5, borderRadius: 3, bgcolor: "action.hover"}}>
          <Stack direction="row" spacing={1} sx={{alignItems: "center", flexWrap: "wrap", rowGap: 0.8}}>
            <Chip size="small" color="primary" label={ROUTE_MODES[mode][0]} />
            {ids.map((id) => {
              const skipped = mode === "all" && status[id] && !status[id].available;
              return <Chip key={id} size="small" variant={skipped ? "outlined" : "filled"} label={PROVIDERS[id].label + (skipped ? " (skipped)" : "")} sx={{fontWeight: 700, bgcolor: skipped ? undefined : PROVIDERS[id].color + "33", opacity: skipped ? 0.65 : 1}} />;
            })}
            <Chip size="small" variant="outlined" label={ids.length === 1 && ids[0] === "azure" ? "SDK expert used" : "SDK expert not used"} />
          </Stack>
          <Typography variant="body2" color="text.secondary" sx={{mt: 1}}>{why}</Typography>
        </Box>
      </Panel>
    </Stack>
  );
}

/* ------------------------------------------------------------- retrieval */
const STRATS = [["bm25", "BM25 only"], ["dense", "Vectors only"], ["hybrid", "Hybrid"], ["hybrid_rerank", "Hybrid + rerank"]];
const MRR = {bm25: 0.68, dense: 0.712, hybrid: 0.764, hybrid_rerank: 0.802};
const ON = {bm25: ["bm25"], dense: ["dense"], hybrid: ["bm25", "dense", "fuse"], hybrid_rerank: ["bm25", "dense", "fuse", "rerank"]};

function Stage({on, title, sub, color = BLUE}) {
  return (
    <Box component={motion.div} animate={{opacity: on ? 1 : 0.32, scale: on ? 1 : 0.97}} transition={{duration: 0.35, ease: EASE}}
      sx={{p: 1.25, px: 1.75, borderRadius: 2.5, border: 1, borderColor: on ? color : "divider", bgcolor: on ? `${color}14` : "transparent", minWidth: 0, transition: "border-color .35s, background-color .35s"}}>
      <Typography variant="body2" sx={{fontWeight: 700}}>{title}</Typography>
      <Typography variant="caption" color="text.secondary" sx={{display: "block", lineHeight: 1.35}}>{sub}</Typography>
    </Box>
  );
}
const Arrow = () => <ChevronRight sx={{color: "text.disabled", alignSelf: "center", transform: "rotate(90deg)", flexShrink: 0, fontSize: 20, my: -0.25}} aria-hidden="true" />;

export function RetrievalDemo({live}) {
  const [s, setS] = useState(live && MRR[live] ? live : "hybrid_rerank");
  const on = ON[s];
  return (
    <Panel title="Try each strategy" hint="Switch strategy to see which stages run. The bars are measured results.">
      <Segmented id="strat" label="Retrieval strategy" value={s} onChange={setS} options={STRATS} size="sm" />
      <Box sx={{display: "flex", flexDirection: "column", gap: 0.5, mt: 2.5}}>
        <Stage on title="Your question" sub="rewritten by the NLP step into a focused search" color={GREEN} /><Arrow />
        <Box sx={{display: "grid", gridTemplateColumns: "repeat(2,minmax(0,1fr))", gap: 1}}>
          <Stage on={on.includes("bm25")} title="BM25 keywords" sub="SQLite FTS5 · top 20" />
          <Stage on={on.includes("dense")} title="Vector search" sub="bge-small in Qdrant · top 20" />
        </Box><Arrow />
        <Stage on={on.includes("fuse")} title="Merge (RRF)" sub="each list gives 1 / (60 + rank); both lists agreeing wins" color={AMBER} /><Arrow />
        <Stage on={on.includes("rerank")} title="Rerank" sub="a cross-encoder reads the question with each candidate and re-scores it" color={AMBER} /><Arrow />
        <Stage on title="Top 5" sub="handed to the SDK expert" color={GREEN} />
      </Box>
      <InView sx={{mt: 3}}>{(seen) => (
        <Stack spacing={1}>
          {STRATS.map(([k, label]) => (
            <Box key={k} sx={{display: "grid", gridTemplateColumns: {xs: "104px minmax(0,1fr) 40px", sm: "130px minmax(0,1fr) 44px"}, alignItems: "center", gap: 1.25}}>
              <Typography variant="caption" sx={{fontWeight: k === s ? 800 : 500, color: k === s ? "text.primary" : "text.secondary"}}>{label}</Typography>
              <Box sx={{height: 10, borderRadius: 5, bgcolor: "action.hover", overflow: "hidden"}}>
                <Box sx={{height: "100%", borderRadius: 5, width: seen ? `${MRR[k] * 100}%` : 0, bgcolor: k === s ? GREEN : "text.disabled", opacity: k === s ? 1 : 0.55,
                  transition: "width 1s cubic-bezier(.22,1,.36,1), background-color .4s, opacity .4s"}} />
              </Box>
              <Typography variant="caption" sx={{fontVariantNumeric: "tabular-nums", textAlign: "right"}}>{MRR[k].toFixed(3)}</Typography>
            </Box>
          ))}
          <Typography variant="caption" color="text.secondary" sx={{pt: 0.5}}>
            MRR@10 on 108 symbol-lookup questions (1 point if the right entry is ranked first, ½ if second, and so on). The questions were written by the same assistant that built the retriever, so read this as a development result, not independent proof.
          </Typography>
        </Stack>
      )}</InView>
    </Panel>
  );
}

/* ------------------------------------------------------------------ gate */
const PRESETS = [
  ["Clear SDK question", {sdk: 0.9, live: 0.15, synthesis: 0.05}],
  ["Needs current docs", {sdk: 0.12, live: 0.92, synthesis: 0.2}],
  ["SDK and docs both fit", {sdk: 0.78, live: 0.64, synthesis: 0.3}],
  ["Compare SDK with docs", {sdk: 0.6, live: 0.55, synthesis: 0.88}],
  ["Just saying hello", {sdk: 0.05, live: 0.1, synthesis: 0.02}],
];
const WHY = {
  none: (r, s) => `The best score (${pct(s[r.top])}%) is under ${pct(GATE_NONE)}%, so no expert runs. A small-talk or off-topic message gets a short direct reply.`,
  synthesis: () => "Synthesis scored highest. It runs alone, because it calls the SDK and live-docs experts itself and then compares what they found.",
  single: (r, s) => `${EXPERTS[r.top].label} leads at ${pct(s[r.top])}%. The runner-up, ${EXPERTS[r.other].label}, is at ${pct(s[r.other])}%, under ${pct(GATE_SECOND)}%, so it stays idle.`,
  both: (r, s) => `${EXPERTS[r.top].label} leads at ${pct(s[r.top])}%, and the runner-up, ${EXPERTS[r.other].label}, clears ${pct(GATE_SECOND)}% (${pct(s[r.other])}%), so both run in parallel.`,
};

export function GateDemo() {
  const [scores, setScores] = useState(PRESETS[0][1]);
  const [preset, setPreset] = useState(0);
  const r = selectExperts(scores);
  return (
    <Panel title="Play the gate" hint="Example scores you can change. For a real question, the gate's actual scores appear in the Routing panel after you ask.">
      <Stack direction="row" sx={{flexWrap: "wrap", gap: 0.8, mb: 2.5}}>
        {PRESETS.map(([label, v], i) => <Chip key={label} size="small" label={label} clickable variant={preset === i ? "filled" : "outlined"} color={preset === i ? "primary" : "default"} onClick={() => { setScores(v); setPreset(i); }} />)}
      </Stack>
      <Stack spacing={2.2}>
        {Object.entries(EXPERTS).map(([k, e]) => {
          const run = r.selected.includes(k), val = Math.round(scores[k] * 100);
          return (
            <Box key={k}>
              <Box sx={{display: "flex", justifyContent: "space-between", alignItems: "baseline", mb: 0.25}}>
                <Typography variant="body2" sx={{fontWeight: 700, color: run ? e.color : "text.primary", transition: "color .35s"}}>{e.label}</Typography>
                <Box sx={{display: "flex", gap: 1, alignItems: "center"}}>
                  <Typography variant="caption" color="text.secondary" sx={{fontVariantNumeric: "tabular-nums"}}>{val}%</Typography>
                  <Chip size="small" label={run ? "runs" : "idle"} sx={{height: 20, minWidth: 48, bgcolor: run ? `${e.color}33` : "action.hover", color: run ? "text.primary" : "text.secondary", transition: "background-color .35s"}} />
                </Box>
              </Box>
              <Box sx={{position: "relative", px: 0.5}}>
                <Slider size="small" value={val} min={0} max={100} aria-label={`${e.label} score`} onChange={(_, v) => { setScores((s) => ({...s, [k]: v / 100})); setPreset(-1); }}
                  sx={{color: e.color, py: 1.2, "& .MuiSlider-thumb": {transition: "box-shadow .2s"}, "& .MuiSlider-rail": {opacity: 0.2}}}
                  marks={[{value: GATE_NONE * 100}, {value: GATE_SECOND * 100}]} />
              </Box>
            </Box>
          );
        })}
      </Stack>
      <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: -0.5, mb: 1.5}}>Tick marks: 30% (minimum to run anything) and 50% (minimum for a second expert).</Typography>
      <Box aria-live="polite" sx={{p: 1.75, borderRadius: 3, bgcolor: "action.hover", minHeight: 72}}>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={`${r.why}-${r.selected.join()}`} initial={{opacity: 0, y: 6}} animate={{opacity: 1, y: 0}} exit={{opacity: 0}} transition={{duration: 0.2, ease: EASE}}>
            <Typography variant="body2" sx={{fontWeight: 650}}>{r.selected.length ? `Runs: ${r.selected.map((k) => EXPERTS[k].label).join(" + ")}` : "Runs: nothing"}</Typography>
            <Typography variant="body2" color="text.secondary">{WHY[r.why](r, scores)}</Typography>
          </motion.div>
        </AnimatePresence>
      </Box>
    </Panel>
  );
}

/* ------------------------------------------------------------ fast path */
const SPEED = {
  loops: {label: "Tool loops", median: 10.1, compare: 18.7, calls: "3 to 5", blocks: [["m", 1.4], ["t", 0.7], ["m", 1.4], ["t", 0.7], ["m", 1.4], ["t", 0.7], ["m", 1.6]]},
  fast: {label: "Fast path", median: 6.2, compare: 9.8, calls: "1", blocks: [["t", 1.3], ["m", 3.2]]},
};
export function SpeedDemo({live}) {
  const [k, setK] = useState(live === "Tool loops" ? "loops" : "fast");
  const d = SPEED[k], total = d.blocks.reduce((a, [, w]) => a + w, 0);
  return (
    <Panel title="Same question, two ways" hint="Measured on six questions with a local model and nothing cached.">
      <Segmented id="speed" label="How experts use the model" value={k} onChange={setK} options={[["loops", "Tool loops"], ["fast", "Fast path"]]} size="sm" />
      <Box sx={{display: "grid", gridTemplateColumns: "repeat(3,minmax(0,1fr))", gap: 1.5, mt: 2.5}}>
        {[["Median answer", d.median, " s", 1], ["Comparison question", d.compare, " s", 1]].map(([label, v, suf, dec]) => (
          <Box key={label} sx={{p: 1.5, borderRadius: 3, border: 1, borderColor: "divider"}}>
            <Typography variant="caption" color="text.secondary">{label}</Typography>
            <Typography variant="h5" sx={{fontWeight: 800, fontVariantNumeric: "tabular-nums"}}><CountUp value={v} suffix={suf} decimals={dec} duration={0.8} /></Typography>
          </Box>
        ))}
        <Box sx={{p: 1.5, borderRadius: 3, border: 1, borderColor: "divider"}}>
          <Typography variant="caption" color="text.secondary">Model calls per expert</Typography>
          <Typography variant="h5" sx={{fontWeight: 800}}>{d.calls}</Typography>
        </Box>
      </Box>
      <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: 2.5, mb: 0.75}}>Shape of one expert's work (not to scale)</Typography>
      <Box sx={{display: "flex", gap: "3px", height: 34}} aria-label={k === "loops" ? "Alternating model and tool steps" : "Tool steps, then one model call"} role="img">
        <AnimatePresence mode="popLayout" initial={false}>
          {d.blocks.map(([kind, w], i) => (
            <Box key={`${k}-${i}`} component={motion.div} layout initial={{opacity: 0, scaleY: 0.4}} animate={{opacity: 1, scaleY: 1}} exit={{opacity: 0}} transition={{duration: 0.4, delay: i * 0.05, ease: EASE}}
              sx={{flex: `${w / total} 1 0`, borderRadius: 1.5, bgcolor: kind === "m" ? BLUE : GREEN, opacity: 0.9, display: "grid", placeItems: "center", color: "#0a0d14", fontSize: 11, fontWeight: 700}}>{w > 1.2 ? (kind === "m" ? "model" : "tools") : ""}</Box>
          ))}
        </AnimatePresence>
      </Box>
      <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: 1.25}}>
        {k === "loops" ? "The model chooses each next step, so it is called again after every tool result." : "Code runs the searches and checks in one go; the model is called once to write the answer. Trade-off: the live expert reads the top-ranked page instead of the model choosing among results."}
      </Typography>
    </Panel>
  );
}

/* ----------------------------------------------------------------- cache */
const NODES = [["You", "browser"], ["L1", "in-process memory"], ["Redis", "shared, survives restarts"], ["Compute", "search + model"]];
const SCENARIOS = {
  first: {label: "New question", steps: [[0, null, "The question arrives."], [1, "miss", "L1 has no copy."], [2, "miss", "Redis has no copy."], [3, "work", "Search and model calls run (typically 5 to 15 s)."], [2, "fill", "The answer is stored in Redis…"], [1, "fill", "…and in L1."], [0, "done", "Answer returned."]], total: "about 6 to 15 s"},
  again: {label: "Repeat", steps: [[0, null, "The same question arrives."], [1, "hit", "L1 has it."], [0, "done", "Returned immediately; Redis and the models are never touched."]], total: "about 1 ms"},
  restart: {label: "After restart", steps: [[0, null, "The question arrives; the server just restarted."], [1, "miss", "L1 is empty (memory was lost)."], [2, "hit", "Redis still has it."], [1, "fill", "L1 is refilled."], [0, "done", "Returned without running a single model."]], total: "a few ms"},
  down: {label: "Redis down", steps: [[0, null, "The question arrives."], [1, "miss", "L1 has no copy."], [2, "skip", "Redis failed 3 times in a row: the circuit breaker skips it for 15 s so requests do not wait on timeouts."], [3, "work", "Search and model calls run."], [1, "fill", "L1 stores the answer, so a repeat is still instant."], [0, "done", "Answer returned. Nothing errored."]], total: "as a new question, then instant"},
};
const MARK = {done: ["answered", GREEN], miss: ["miss", RED], hit: ["hit", GREEN], fill: ["stored", BLUE], skip: ["skipped", AMBER], work: ["working", AMBER]};

export function CacheDemo({live}) {
  const reduce = useReduce();
  const [key, setKey] = useState("first");
  const [step, setStep] = useState(0);
  const sc = SCENARIOS[key];
  const timer = useRef(null);
  const si = Math.min(step, sc.steps.length - 1); // `step` is reset in an effect, so it can briefly outlast a shorter scenario
  const play = (k = key) => {
    clearInterval(timer.current);
    const n = SCENARIOS[k].steps.length;
    if (reduce) { setStep(n - 1); return; }
    setStep(0);
    let i = 0;
    timer.current = setInterval(() => { i += 1; setStep(i); if (i >= n - 1) clearInterval(timer.current); }, 1050);
  };
  useEffect(() => { play(key); return () => clearInterval(timer.current); }, [key, reduce]); // eslint-disable-line react-hooks/exhaustive-deps
  const marks = {};
  sc.steps.slice(0, si + 1).forEach(([n, m]) => { if (m) marks[n] = m; });
  const [at, , text] = sc.steps[si];
  const options = Object.entries(SCENARIOS).map(([k, v]) => [k, v.label]);
  return (
    <Panel title="Follow a request through the layers" hint={live === "L1 only" ? "This system is currently running without Redis, so the Redis steps below would be skipped." : "Pick a situation and watch where the answer is found."}>
      <Box sx={{overflowX: "auto", pb: 0.5, mx: -0.5, px: 0.5}}><Segmented id="cache" label="Scenario" value={key} onChange={(k) => { setStep(0); setKey(k); }} options={options} size="sm" /></Box>
      <Box sx={{position: "relative", mt: 3.5, mb: 1}}>
        <Box sx={{display: "grid", gridTemplateColumns: "repeat(4,minmax(0,1fr))", gap: {xs: 0.75, sm: 1.5}}}>
          {NODES.map(([name, sub], i) => {
            const m = marks[i], [mt, mc] = m ? MARK[m] : [null, null];
            const here = at === i;
            return (
              <Box key={name} sx={{p: {xs: 1, sm: 1.5}, borderRadius: 3, border: 1, borderColor: here ? "primary.main" : "divider", bgcolor: m ? `${mc}12` : "transparent", textAlign: "center", minWidth: 0,
                transform: here ? "translateY(-3px)" : "none", boxShadow: here ? (t) => `0 10px 28px -14px ${t.palette.primary.main}` : "none", transition: "all .4s cubic-bezier(.22,1,.36,1)"}}>
                <Typography sx={{fontWeight: 800, fontSize: {xs: 13, sm: 15}}}>{name}</Typography>
                <Typography variant="caption" color="text.secondary" sx={{display: {xs: "none", sm: "block"}, lineHeight: 1.25}}>{sub}</Typography>
                <Box sx={{height: 22, mt: 0.75, display: "grid", placeItems: "center"}}>
                  <AnimatePresence mode="wait" initial={false}>{m && <Chip key={m} component={motion.div} initial={{opacity: 0, scale: 0.7}} animate={{opacity: 1, scale: 1}} exit={{opacity: 0}} transition={{duration: 0.25}} size="small" label={mt} sx={{height: 20, fontSize: 11, bgcolor: `${mc}30`, fontWeight: 700}} />}</AnimatePresence>
                </Box>
              </Box>
            );
          })}
        </Box>
      </Box>
      <Box aria-live="polite" sx={{display: "flex", alignItems: "center", gap: 1.5, p: 1.5, borderRadius: 3, bgcolor: "action.hover", minHeight: 64}}>
        <Box sx={{flex: 1, minWidth: 0}}>
          <Typography variant="caption" color="text.secondary">Step {si + 1} of {sc.steps.length}</Typography>
          <AnimatePresence mode="wait" initial={false}><motion.div key={`${key}-${si}`} initial={{opacity: 0, y: 5}} animate={{opacity: 1, y: 0}} exit={{opacity: 0}} transition={{duration: 0.2}}>
            <Typography variant="body2" sx={{fontWeight: 600}}>{text}</Typography></motion.div></AnimatePresence>
        </Box>
        <Button size="small" startIcon={<Replay />} onClick={() => play()} sx={{flexShrink: 0}}>Replay</Button>
      </Box>
      <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: 1.25}}>Total time here: <b>{sc.total}</b>.</Typography>
    </Panel>
  );
}
