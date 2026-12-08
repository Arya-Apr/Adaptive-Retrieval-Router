"use client";
import {useCallback, useEffect, useState} from "react";
import {Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis} from "recharts";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import FormControlLabel from "@mui/material/FormControlLabel";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import {Reveal, CountUp} from "./motion";
import {api} from "../lib/api";
import {EXPERTS, INTENTS, ms} from "../lib/format";

const PALETTE = ["#6f7cff", "#2dd4a8", "#ffb454", "#ff6b6b", "#a3abc7"];

function Kpi({label, value, suffix = "", decimals = 0, hint}) {
  return <Paper variant="outlined" sx={{p: 2.2, borderRadius: 3}}><Typography variant="overline" color="text.secondary">{label}</Typography>
    <Typography variant="h4" component="div" sx={{fontWeight: 800}}><CountUp value={value} suffix={suffix} decimals={decimals} /></Typography>
    {hint && <Typography variant="caption" color="text.secondary">{hint}</Typography>}</Paper>;
}

export default function Dashboard() {
  const [m, setM] = useState(null);
  const [traces, setTraces] = useState([]);
  const [err, setErr] = useState(null);
  const [auto, setAuto] = useState(true);
  const [open, setOpen] = useState(null);
  const load = useCallback(async () => {
    try { const [a, b] = await Promise.all([api.metrics(), api.traces(25)]); setM(a); setTraces(b); setErr(null); } catch (e) { setErr(e); }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (!auto) return; const t = setInterval(load, 5000); return () => clearInterval(t); }, [auto, load]);
  // Charts animate in once; the 5 s refresh must update them in place, not replay the entrance every time.
  const [anim, setAnim] = useState(true);
  useEffect(() => { if (!m) return undefined; const id = setTimeout(() => setAnim(false), 1500); return () => clearTimeout(id); }, [!!m]); // eslint-disable-line react-hooks/exhaustive-deps
  const t = m?.traces, caches = m?.cache || {};
  const lat = t?.latency_ms ? Object.entries(t.latency_ms).map(([k, v]) => ({stage: k, p50: v.p50, p95: v.p95})) : [];
  const gateData = t?.gate_methods ? Object.entries(t.gate_methods).map(([name, value]) => ({name, value})) : [];
  const actData = t?.expert_activations ? Object.entries(t.expert_activations).map(([k, value]) => ({name: EXPERTS[k]?.label.replace(" expert", "") || k, value, fill: EXPERTS[k]?.color})) : [];
  const cacheData = Object.entries(caches).map(([layer, c]) => ({layer, "hit rate": Math.round((c.hit_rate || 0) * 100), hits: c.hit || 0, misses: c.miss || 0}));
  return (
    <Box sx={{py: 4}}>
      <Stack direction="row"  spacing={2} sx={{alignItems: "center", rowGap: 1, flexWrap: "wrap", mb: 3}}>
        <Typography variant="h3" sx={{flex: 1, fontSize: {xs: "2rem", md: "2.6rem"}}}>Live dashboard</Typography>
        <FormControlLabel control={<Switch checked={auto} onChange={(e) => setAuto(e.target.checked)} />} label="Auto-refresh (5 s)" />
        <Button variant="outlined" onClick={load}>Refresh</Button>
      </Stack>
      {err && <Alert severity="error" sx={{mb: 2}}>{err.message}</Alert>}
      {!m && !err && <Typography color="text.secondary">Loading metrics…</Typography>}
      {m && !t?.requests && <Alert severity="info" sx={{mb: 3}}>No requests yet. Ask a question on the Ask tab and the charts fill in. Metrics cover the server process since it started.</Alert>}
      {m && t?.requests > 0 && <>
        <Box sx={{display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 2, mb: 3}}>
          <Reveal><Kpi label="Requests" value={t.requests} hint={`${t.degraded} degraded`} /></Reveal>
          <Reveal delay={0.05}><Kpi label="Median latency" value={(t.latency_ms.total?.p50 || 0) / 1000} suffix=" s" decimals={1} hint={`p95 ${ms(t.latency_ms.total?.p95)}`} /></Reveal>
          <Reveal delay={0.1}><Kpi label="Gate cache hits" value={t.gate_cache_hits} hint="routing decisions reused" /></Reveal>
          <Reveal delay={0.15}><Kpi label="Model calls" value={t.llm_calls} hint={`${(t.prompt_tokens + t.completion_tokens).toLocaleString()} tokens`} /></Reveal>
          <Reveal delay={0.2}><Kpi label="Cost" value={t.cost_usd} suffix=" USD" decimals={2} hint="local model: free" /></Reveal>
        </Box>
        <Box sx={{display: "grid", gap: 3, gridTemplateColumns: {xs: "1fr", md: "1fr 1fr"}}}>
          <Reveal><Paper variant="outlined" sx={{p: 3, borderRadius: 4, height: 340}}><Typography variant="h6">Stage latency (p50 vs p95)</Typography>
            <ResponsiveContainer width="100%" height="88%"><BarChart data={lat}><CartesianGrid vertical={false} strokeOpacity={0.15} /><XAxis dataKey="stage" tick={{fill: "currentColor"}} /><YAxis tickFormatter={ms} tick={{fill: "currentColor", fontSize: 12}} width={56} />
              <RTooltip formatter={(v) => ms(v)} contentStyle={{borderRadius: 10}} /><Legend /><Bar isAnimationActive={anim} animationDuration={800} animationEasing="ease-out" dataKey="p50" fill="#6f7cff" radius={[6, 6, 0, 0]} /><Bar isAnimationActive={anim} animationDuration={800} animationEasing="ease-out" dataKey="p95" fill="#ffb454" radius={[6, 6, 0, 0]} /></BarChart></ResponsiveContainer></Paper></Reveal>
          <Reveal delay={0.1}><Paper variant="outlined" sx={{p: 3, borderRadius: 4, height: 340}}><Typography variant="h6">Expert activations</Typography>
            <ResponsiveContainer width="100%" height="88%"><BarChart data={actData} layout="vertical"><CartesianGrid horizontal={false} strokeOpacity={0.15} /><XAxis type="number" allowDecimals={false} tick={{fill: "currentColor"}} /><YAxis type="category" dataKey="name" width={80} tick={{fill: "currentColor"}} />
              <RTooltip contentStyle={{borderRadius: 10}} /><Bar isAnimationActive={anim} animationDuration={800} animationEasing="ease-out" dataKey="value" radius={[0, 6, 6, 0]}>{actData.map((d, i) => <Cell key={i} fill={d.fill || PALETTE[i % 5]} />)}</Bar></BarChart></ResponsiveContainer></Paper></Reveal>
          <Reveal><Paper variant="outlined" sx={{p: 3, borderRadius: 4, height: 340}}><Typography variant="h6">Cache hit rate by layer (%)</Typography>
            <ResponsiveContainer width="100%" height="88%"><BarChart data={cacheData}><CartesianGrid vertical={false} strokeOpacity={0.15} /><XAxis dataKey="layer" tick={{fill: "currentColor"}} /><YAxis domain={[0, 100]} tick={{fill: "currentColor"}} width={36} />
              <RTooltip contentStyle={{borderRadius: 10}} /><Bar isAnimationActive={anim} animationDuration={800} animationEasing="ease-out" dataKey="hit rate" fill="#2dd4a8" radius={[6, 6, 0, 0]} /></BarChart></ResponsiveContainer></Paper></Reveal>
          <Reveal delay={0.1}><Paper variant="outlined" sx={{p: 3, borderRadius: 4, height: 340}}><Typography variant="h6">Which gate decided</Typography>
            <ResponsiveContainer width="100%" height="88%"><PieChart><Pie isAnimationActive={anim} animationDuration={800} data={gateData} dataKey="value" nameKey="name" innerRadius="55%" outerRadius="80%" paddingAngle={3}>{gateData.map((_, i) => <Cell key={i} fill={PALETTE[i % 5]} />)}</Pie><RTooltip contentStyle={{borderRadius: 10}} /><Legend /></PieChart></ResponsiveContainer></Paper></Reveal>
        </Box>
      </>}
      <Reveal><Typography variant="h5" sx={{mt: 5, mb: 1.5}}>Recent requests</Typography>
        <Paper variant="outlined" sx={{borderRadius: 4, overflowX: "auto"}}>
          <Table size="small" aria-label="Recent requests"><TableHead><TableRow><TableCell>Time</TableCell><TableCell>Intent</TableCell><TableCell>Experts</TableCell><TableCell align="right">Total</TableCell><TableCell align="right">Tokens</TableCell><TableCell>Flags</TableCell></TableRow></TableHead>
            <TableBody>{traces.length === 0 && <TableRow><TableCell colSpan={6} sx={{color: "text.secondary"}}>No traces yet.</TableCell></TableRow>}
              {traces.map((x) => <TableRow key={x.request_id} hover onClick={() => setOpen(x)} sx={{cursor: "pointer"}} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setOpen(x)}>
                <TableCell>{new Date(x.ts).toLocaleTimeString()}</TableCell><TableCell>{INTENTS[x.intent]?.[0] || x.intent || "n/a"}</TableCell>
                <TableCell>{x.gate.executed.length ? x.gate.executed.join(" + ") : "none"}</TableCell><TableCell align="right" sx={{fontFamily: "monospace"}}>{ms(x.stages_ms?.total)}</TableCell>
                <TableCell align="right" sx={{fontFamily: "monospace"}}>{(x.prompt_tokens + x.completion_tokens).toLocaleString()}</TableCell>
                <TableCell><Stack direction="row" spacing={0.5}>{x.stages_ms?.cache != null && <Chip size="small" color="secondary" label="cache" />}{x.degraded && <Chip size="small" color="warning" label="degraded" />}{x.nlp_adjusted && <Chip size="small" label="rerouted" />}</Stack></TableCell></TableRow>)}</TableBody></Table>
        </Paper></Reveal>
      <Dialog open={!!open} onClose={() => setOpen(null)} maxWidth="md" fullWidth><DialogTitle>Trace {open?.request_id?.slice(0, 8)}</DialogTitle>
        <DialogContent><Box component="pre" sx={{fontSize: 12, overflow: "auto", p: 2, borderRadius: 2, bgcolor: "action.hover"}}>{open && JSON.stringify(open, null, 2)}</Box></DialogContent></Dialog>
    </Box>
  );
}
