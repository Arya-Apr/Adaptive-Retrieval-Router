"use client";
import {useEffect, useRef, useState} from "react";
import {AnimatePresence, motion, useInView} from "framer-motion";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import Pause from "@mui/icons-material/PauseRounded";
import Play from "@mui/icons-material/PlayArrowRounded";
import Prev from "@mui/icons-material/ArrowBackRounded";
import Next from "@mui/icons-material/ArrowForwardRounded";
import {EASE, useReduce} from "../motion";
import {JOURNEY} from "../../lib/guide";

const TITLES = {status: "Status", retrieval: "Retrieval", gate: "Gate", speed: "Fast path", cache: "Cache"};

/** The whole pipeline as seven clickable steps. It plays itself once it scrolls into view, and stops the moment you take over. */
export default function Journey({live, colors}) {
  const reduce = useReduce();
  const ref = useRef(null);
  const seen = useInView(ref, {amount: 0.4});
  const [i, setI] = useState(0);
  const [auto, setAuto] = useState(true);
  const n = JOURNEY.length;
  useEffect(() => {
    if (!auto || !seen || reduce) return undefined;
    const t = setInterval(() => setI((x) => (x + 1) % n), 5200);
    return () => clearInterval(t);
  }, [auto, seen, reduce, n]);
  const go = (k) => { setAuto(false); setI((k + n) % n); };
  const step = JOURNEY[i];
  const onKey = (e) => {
    if (e.key === "ArrowRight") { e.preventDefault(); go(i + 1); document.getElementById(`step-${(i + 1) % n}`)?.focus(); }
    if (e.key === "ArrowLeft") { e.preventDefault(); go(i - 1); document.getElementById(`step-${(i - 1 + n) % n}`)?.focus(); }
  };
  return (
    <Paper ref={ref} variant="outlined" sx={{p: {xs: 2, md: 4}, borderRadius: "24px"}}>
      <Box sx={{overflowX: "auto", mx: {xs: -1, md: 0}, px: {xs: 1, md: 0}, pb: 1}}>
        <Box role="tablist" aria-label="Stages of one question" onKeyDown={onKey} sx={{position: "relative", display: "flex", justifyContent: "space-between", minWidth: 560, pt: 0.5}}>
          <Box sx={{position: "absolute", left: 20, right: 20, top: 22, height: 3, borderRadius: 2, bgcolor: "divider"}} aria-hidden="true">
            <Box component={motion.div} animate={{width: `${(i / (n - 1)) * 100}%`}} transition={{duration: reduce ? 0 : 0.6, ease: EASE}} sx={{height: "100%", borderRadius: 2, background: "linear-gradient(90deg,#6f7cff,#2dd4a8)"}} />
          </Box>
          {JOURNEY.map((s, k) => {
            const on = k === i, done = k < i;
            return (
              <Box key={s.id} id={`step-${k}`} component="button" type="button" role="tab" aria-selected={on} aria-controls="journey-panel" tabIndex={on ? 0 : -1} onClick={() => go(k)}
                sx={{position: "relative", zIndex: 1, border: 0, bgcolor: "transparent", cursor: "pointer", p: 0, font: "inherit", color: "inherit", display: "flex", flexDirection: "column", alignItems: "center", gap: 1, width: 78,
                  "&:focus-visible": {outline: "2px solid", outlineColor: "primary.main", outlineOffset: 4, borderRadius: 3}}}>
                <Box sx={{width: 40, height: 40, borderRadius: "50%", display: "grid", placeItems: "center", fontWeight: 800, fontSize: 15, border: 2, borderColor: on || done ? "transparent" : "divider",
                  color: on || done ? "#0a0d14" : "text.secondary", bgcolor: on || done ? "transparent" : "background.paper",
                  background: on || done ? "linear-gradient(135deg,#8d99ff,#2dd4a8)" : undefined, transform: on ? "scale(1.14)" : "scale(1)",
                  boxShadow: on ? "0 8px 24px -8px rgba(111,124,255,.8)" : "none", transition: "transform .45s cubic-bezier(.22,1,.36,1), box-shadow .45s, background-color .3s, color .3s"}}>{k + 1}</Box>
                <Typography variant="caption" sx={{fontWeight: on ? 800 : 500, color: on ? "text.primary" : "text.secondary", textAlign: "center", lineHeight: 1.2, transition: "color .3s"}}>
                  {s.short}
                </Typography>
              </Box>
            );
          })}
        </Box>
      </Box>

      <Box id="journey-panel" role="tabpanel" aria-live="polite" sx={{mt: 3, minHeight: {xs: 210, md: 150}}}>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={step.id} initial={{opacity: 0, y: 12}} animate={{opacity: 1, y: 0}} exit={reduce ? {opacity: 0} : {opacity: 0, y: -8}} transition={{duration: reduce ? 0 : 0.3, ease: EASE}}>
            <Typography variant="overline" color="text.secondary">Step {i + 1} of {n}</Typography>
            <Typography variant="h5" sx={{mb: 1}}>{step.title}</Typography>
            <Typography color="text.secondary" sx={{maxWidth: 760}}>{step.body}</Typography>
            {step.uses.length > 0 && (
              <Stack direction="row" sx={{flexWrap: "wrap", gap: 1, mt: 2, alignItems: "center"}}>
                <Typography variant="caption" color="text.secondary">Uses</Typography>
                {step.uses.map((u) => (
                  <Chip key={u} component="a" href={`#${u}`} clickable size="small" label={`${TITLES[u]}: ${live[u === "status" ? "status" : u]}`} sx={{bgcolor: `${colors[u]}26`, fontWeight: 650}} />
                ))}
              </Stack>
            )}
          </motion.div>
        </AnimatePresence>
      </Box>

      <Stack direction="row" spacing={1} sx={{mt: 2, alignItems: "center"}}>
        <Button size="small" startIcon={<Prev />} onClick={() => go(i - 1)}>Back</Button>
        <Button size="small" endIcon={<Next />} onClick={() => go(i + 1)}>Next</Button>
        <Box sx={{flex: 1}} />
        {!reduce && <Tooltip title={auto ? "Pause the tour" : "Play the tour"}><IconButton size="small" aria-label={auto ? "Pause the tour" : "Play the tour"} onClick={() => setAuto((a) => !a)}>{auto ? <Pause /> : <Play />}</IconButton></Tooltip>}
      </Stack>
    </Paper>
  );
}
