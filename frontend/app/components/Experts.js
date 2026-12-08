"use client";
import {useState} from "react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import LinearProgress from "@mui/material/LinearProgress";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import ExpandMore from "@mui/icons-material/ExpandMoreRounded";
import {Reveal} from "./motion";
import Cited from "./Cited";
import {EXPERTS, band, ms, pct, safeUrl, SOURCES} from "../lib/format";

const STATUS = {ok: ["Completed", "success"], degraded: ["Completed, degraded", "warning"], timeout: ["Timed out", "error"], error: ["Failed", "error"]};

function Steps({steps}) {
  if (!steps?.length) return null;
  const max = Math.max(...steps.map((s) => s.ms), 1);
  return (
    <Box sx={{mt: 2}}>
      <Typography variant="overline" color="text.secondary">Step log</Typography>
      <Stack spacing={1} sx={{mt: 0.5}}>
        {steps.map((s, i) => (
          <Box key={i} sx={{display: "grid", gridTemplateColumns: "64px 1fr 70px", gap: 1.5, alignItems: "center"}}>
            <Chip size="small" label={s.kind === "llm" ? "model" : "tool"} color={s.kind === "llm" ? "primary" : "secondary"} variant="outlined" />
            <Box sx={{minWidth: 0}}>
              <Typography variant="body2" noWrap title={s.detail} sx={{fontFamily: "monospace"}}>{s.name}{s.detail ? ` · ${s.detail}` : ""}</Typography>
              <LinearProgress variant="determinate" value={Math.max(3, (s.ms / max) * 100)} color={s.kind === "llm" ? "primary" : "secondary"} sx={{height: 4, borderRadius: 2, mt: 0.4}} aria-hidden="true" />
            </Box>
            <Typography variant="caption" sx={{textAlign: "right", fontFamily: "monospace"}}>{ms(s.ms)}</Typography>
          </Box>
        ))}
      </Stack>
    </Box>
  );
}

export default function Experts({experts, expanded, onExpand, onCite}) {
  const [local, setLocal] = useState({});
  const isOpen = (name) => (expanded === name ? true : local[name] ?? false);
  return (
    <Stack spacing={1.5}>
      {experts.map((e, i) => {
        const meta = EXPERTS[e.expert] || {label: e.expert, blurb: "", color: "#888"}, b = band(e.confidence), [st, stColor] = STATUS[e.status] || [e.status, "default"];
        return (
          <Reveal key={e.expert} delay={i * 0.08}>
            <Accordion id={`expert-${e.expert}`} expanded={isOpen(e.expert)} onChange={(_, v) => { setLocal((l) => ({...l, [e.expert]: v})); if (!v && expanded === e.expert) onExpand?.(null); }}
              variant="outlined" disableGutters sx={{borderRadius: "16px !important", overflow: "hidden", borderLeft: `4px solid ${meta.color}`, "&:before": {display: "none"}}}>
              <AccordionSummary expandIcon={<ExpandMore />}>
                <Stack direction="row" spacing={1.5}  sx={{alignItems: "center", rowGap: 0.5, flexWrap: "wrap", width: "100%", pr: 1}}>
                  <Typography sx={{fontWeight: 750, minWidth: 140}}>{meta.label}</Typography>
                  <Chip size="small" color={stColor} label={st} />
                  {e.mode === "deterministic" && <Chip size="small" variant="outlined" label="no-LLM mode" />}
                  <Box sx={{flex: 1}} />
                  {e.answer && <Chip size="small" variant="outlined" sx={{color: b.color, borderColor: b.color}} label={`${pct(e.confidence)}% · ${b.label.split(" ")[0]}`} />}
                  <Typography variant="caption" sx={{fontFamily: "monospace"}}>{ms(e.latency_ms)}</Typography>
                </Stack>
              </AccordionSummary>
              <AccordionDetails>
                <Typography variant="body2" color="text.secondary" sx={{mb: 1.5}}>{meta.blurb}</Typography>
                {e.answer ? <Typography sx={{whiteSpace: "pre-wrap", overflowWrap: "anywhere", lineHeight: 1.7}}><Cited text={e.answer} citations={e.citations} onCite={() => {}} /></Typography>
                  : <Typography color="text.secondary">{e.status === "timeout" || e.status === "error" ? "This expert produced no answer." : "No answer."}</Typography>}
                {e.warnings?.map((w) => <Typography key={w} variant="body2" color="warning.main" sx={{mt: 1}}>{w}</Typography>)}
                {e.citations?.length > 0 && <Stack spacing={0.6} sx={{mt: 2}}>
                  <Typography variant="overline" color="text.secondary">Sources used by this expert</Typography>
                  {e.citations.map((c) => { const href = safeUrl(c.url); return (
                    <Typography key={c.id} variant="body2" sx={{overflowWrap: "anywhere"}}><b>{c.id}.</b> {href ? <a href={href} target="_blank" rel="noreferrer">{c.title}</a> : c.title}
                      <Typography component="span" variant="caption" color="text.secondary"> · {SOURCES[c.source] || c.source}{c.score != null ? ` · relevance ${pct(c.score)}%` : ""}</Typography></Typography>); })}
                </Stack>}
                <Steps steps={e.steps} />
                <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: 1.5}}>{e.usage?.llm_calls ?? 0} model call(s) · {(e.usage?.prompt_tokens ?? 0).toLocaleString()} tokens in · {(e.usage?.completion_tokens ?? 0).toLocaleString()} out</Typography>
              </AccordionDetails>
            </Accordion>
          </Reveal>
        );
      })}
    </Stack>
  );
}
