"use client";
import {motion} from "framer-motion";
import {useReduce} from "./motion";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AltRoute from "@mui/icons-material/AltRouteRounded";
import {EXPERTS, GATE_NONE, GATE_SECOND, pct} from "../lib/format";

const METHODS = {finetuned: "Fine-tuned LoRA gate", llm: "Prompted LLM gate", heuristic: "Heuristic gate (fallback)"};

export default function Routing({gate, onExpert}) {
  const reduce = useReduce();
  return (
    <Paper variant="outlined" sx={{p: {xs: 2, md: 3}, borderRadius: 4, height: "100%"}}>
      <Stack direction="row"  spacing={1} sx={{alignItems: "center", rowGap: 1, flexWrap: "wrap", mb: 2}}>
        <AltRoute color="primary" /><Typography variant="h6" sx={{flex: "1 1 auto", whiteSpace: "nowrap"}}>Routing</Typography>
        <Chip size="small" label={METHODS[gate.method] || gate.method} />
        {gate.cached && <Chip size="small" color="secondary" label="cached decision" />}
        <Chip size="small" variant="outlined" label={`${Math.round(gate.latency_ms)} ms`} />
      </Stack>
      <Stack spacing={2.2}>
        {Object.keys(EXPERTS).map((name, i) => {
          const score = gate.scores?.[name] ?? 0, picked = gate.selected.includes(name), pulled = !picked && gate.executed.includes(name), on = picked || pulled;
          return (
            <Box key={name} onClick={() => on && onExpert?.(name)} sx={{cursor: on ? "pointer" : "default", opacity: on ? 1 : 0.6}} role={on ? "button" : undefined} tabIndex={on ? 0 : -1}
              onKeyDown={(e) => on && e.key === "Enter" && onExpert?.(name)} aria-label={`${EXPERTS[name].label}: ${pct(score)} percent, ${picked ? "activated" : pulled ? "pulled in by synthesis" : "not activated"}`}>
              <Stack direction="row" sx={{justifyContent: "space-between", alignItems: "baseline"}}><Typography sx={{fontWeight: 700, color: on ? EXPERTS[name].color : undefined}}>{EXPERTS[name].label}</Typography>
                <Typography variant="body2" sx={{fontFamily: "monospace"}}>{pct(score)}%</Typography></Stack>
              <Box sx={{position: "relative", height: 10, borderRadius: 5, bgcolor: "action.hover", my: 0.8}}>
                <Box component={motion.div} initial={{width: 0}} whileInView={{width: `${score * 100}%`}} viewport={{once: true}} transition={{duration: reduce ? 0 : 0.9, delay: reduce ? 0 : i * 0.12, ease: [0.2, 0.7, 0.2, 1]}}
                  sx={{height: "100%", borderRadius: 5, bgcolor: EXPERTS[name].color}} />
                {[GATE_NONE, GATE_SECOND].map((m) => <Box key={m} aria-hidden="true" sx={{position: "absolute", top: -3, bottom: -3, left: `${m * 100}%`, width: 2, bgcolor: "text.primary", opacity: 0.4}} />)}
              </Box>
              <Typography variant="caption" color={on ? "text.primary" : "text.secondary"}>{picked ? "✓ Activated" : pulled ? "✓ Pulled in by synthesis" : "Not activated"}</Typography>
            </Box>
          );
        })}
      </Stack>
      <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: 2}}>
        {gate.executed.length === 0 ? `No expert reached ${pct(GATE_NONE)}%: this was small talk.` : `The top expert runs once it clears ${pct(GATE_NONE)}%; a second joins at ${pct(GATE_SECOND)}% (ticks). Click an active expert to jump to its card.`}
      </Typography>
      {gate.warnings?.map((w) => <Typography key={w} variant="body2" color="warning.main" sx={{mt: 1}}>{w}</Typography>)}
    </Paper>
  );
}
