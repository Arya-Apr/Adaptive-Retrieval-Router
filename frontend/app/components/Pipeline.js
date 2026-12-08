"use client";
import {useMemo, useState} from "react";
import {Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis} from "recharts";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import Timeline from "@mui/icons-material/TimelineRounded";
import {EXPERTS, ms} from "../lib/format";

const STAGE = {cache: ["Cache", "#2dd4a8", "Answer served from memory"], gate: ["Gate", "#8d99ff", "The gate scored the experts"],
  experts: ["Experts", "#2dd4a8", "Activated experts ran in parallel"], synthesis: ["Synthesis", "#ffb454", "Compared the SDK with the docs"],
  judge: ["Judge", "#a3abc7", "Aggregated answers and citations"], shared_wait: ["Shared wait", "#a3abc7", "Waited on an identical in-flight request"]};

export default function Pipeline({data, trace}) {
  const t = data.timings_ms || {};
  const rows = useMemo(() => {
    let at = 0;
    return ["cache", "gate", "experts", "synthesis", "judge"].filter((k) => t[k] != null).map((k) => {
      const row = {key: k, name: STAGE[k][0], start: at, dur: Math.max(t[k], 0.5), color: STAGE[k][1]};
      at += t[k];
      return row;
    });
  }, [t]);
  const [sel, setSel] = useState(null);
  const active = rows.find((r) => r.key === sel);
  const expertRows = data.experts.map((e) => ({name: EXPERTS[e.expert]?.label.replace(" expert", "") || e.expert, expert: e.expert,
    model: Math.round(e.steps.filter((s) => s.kind === "llm").reduce((a, s) => a + s.ms, 0)), tools: Math.round(e.steps.filter((s) => s.kind === "tool").reduce((a, s) => a + s.ms, 0))}));
  return (
    <Paper variant="outlined" sx={{p: {xs: 2, md: 3}, borderRadius: 4}}>
      <Stack direction="row"  spacing={1} sx={{alignItems: "center", rowGap: 1, flexWrap: "wrap", mb: 1}}>
        <Timeline color="primary" /><Typography variant="h6" sx={{flex: "1 1 auto", whiteSpace: "nowrap"}}>Where the time went</Typography>
        <Chip label={`total ${ms(t.total)}`} variant="outlined" />
        {data.served_from_cache && <Chip color="secondary" label={`from cache · answered ${Math.round(data.cache_age_s)} s ago`} />}
      </Stack>
      {data.served_from_cache ? (
        <Typography color="text.secondary" sx={{my: 2}}>Answered from memory in {ms(t.total)}: no model or search ran. A new question runs the full pipeline (typically 5 to 15 s). The expert breakdown below is from the original run.</Typography>
      ) : (<>
      <Box sx={{height: 40 + rows.length * 46}} role="img" aria-label={`Stage waterfall: ${rows.map((r) => `${r.name} ${ms(r.dur)}`).join(", ")}`}>
        <ResponsiveContainer>
          <BarChart data={rows} layout="vertical" margin={{left: 8, right: 24, top: 4, bottom: 4}} onClick={(e) => e?.activeLabel && setSel(rows.find((r) => r.name === e.activeLabel)?.key)}>
            <CartesianGrid horizontal={false} strokeOpacity={0.15} />
            <XAxis type="number" tickFormatter={(v) => ms(v)} tick={{fill: "currentColor", fontSize: 12}} />
            <YAxis type="category" dataKey="name" width={84} tick={{fill: "currentColor", fontSize: 13}} />
            <RTooltip cursor={{fillOpacity: 0.06}} formatter={(v, n) => (n === "start" ? null : [ms(v), "duration"])} contentStyle={{borderRadius: 10}} />
            <Bar dataKey="start" stackId="a" fill="transparent" isAnimationActive={false} />
            <Bar dataKey="dur" stackId="a" radius={6} animationDuration={900} style={{cursor: "pointer"}}>
              {rows.map((r) => <Cell key={r.key} fill={r.color} fillOpacity={sel && sel !== r.key ? 0.35 : 1} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </Box>
      <Typography variant="body2" color="text.secondary" sx={{minHeight: 24}}>{active ? `${active.name}: ${ms(active.dur)}, starting at +${ms(active.start)}. ${STAGE[active.key][2]}.` : "Click a bar to inspect a stage."}</Typography>
      </>)}
      {expertRows.some((r) => r.model + r.tools > 0) && <>
        <Typography variant="subtitle2" sx={{mt: 2.5, mb: 0.5}}>Inside each expert: model vs tools</Typography>
        <Box sx={{height: 30 + expertRows.length * 44}}>
          <ResponsiveContainer>
            <BarChart data={expertRows} layout="vertical" margin={{left: 8, right: 24}}>
              <XAxis type="number" tickFormatter={(v) => ms(v)} tick={{fill: "currentColor", fontSize: 12}} />
              <YAxis type="category" dataKey="name" width={84} tick={{fill: "currentColor", fontSize: 13}} />
              <RTooltip formatter={(v, n) => [ms(v), n]} contentStyle={{borderRadius: 10}} />
              <Bar dataKey="model" stackId="b" name="model" fill="#8d99ff" animationDuration={900} />
              <Bar dataKey="tools" stackId="b" name="tools" fill="#2dd4a8" radius={[0, 6, 6, 0]} animationDuration={900} />
            </BarChart>
          </ResponsiveContainer>
        </Box>
      </>}
      {trace ? (
        <Box sx={{display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(120px,1fr))", gap: 2, mt: 2, pt: 2, borderTop: 1, borderColor: "divider"}}>
          {[["Model calls", trace.llm_calls], ["Tokens in", trace.prompt_tokens?.toLocaleString()], ["Tokens out", trace.completion_tokens?.toLocaleString()],
            ["Model time", `${trace.llm_seconds} s`], ["Cost", trace.cost_usd === 0 ? "$0 (local)" : `$${trace.cost_usd}`]].map(([k, v]) => (
            <Box key={k}><Typography variant="overline" color="text.secondary">{k}</Typography><Typography sx={{fontFamily: "monospace", fontWeight: 700}}>{v}</Typography></Box>))}
        </Box>
      ) : !data.served_from_cache && <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: 2}}>Loading token and cost details…</Typography>}
    </Paper>
  );
}
