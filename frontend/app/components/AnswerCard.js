"use client";
import {useState} from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Paper from "@mui/material/Paper";
import Snackbar from "@mui/material/Snackbar";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import ContentCopy from "@mui/icons-material/ContentCopyRounded";
import Download from "@mui/icons-material/DownloadRounded";
import ThumbUp from "@mui/icons-material/ThumbUpAltOutlined";
import ThumbDown from "@mui/icons-material/ThumbDownAltOutlined";
import Bolt from "@mui/icons-material/BoltRounded";
import Gauge from "./Gauge";
import Cited from "./Cited";
import {band, followUps, ms} from "../lib/format";

export default function AnswerCard({data, onCite, onAsk, headingRef}) {
  const [toast, setToast] = useState("");
  const [vote, setVote] = useState(() => { try { return localStorage.getItem(`atlas-vote-${data.request_id}`); } catch { return null; } });
  const quiet = data.experts.length === 0, b = band(data.confidence);
  const copy = async () => {
    const refs = data.citations.map((c) => `[${c.id}] ${c.title} ${c.url}`).join("\n");
    try { await navigator.clipboard.writeText(`${data.answer}\n\nSources:\n${refs}`); setToast("Answer and sources copied"); } catch { setToast("Copy is not available in this browser"); }
  };
  const exportJson = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: "application/json"}));
    a.download = `atlas-${data.request_id.slice(0, 8)}.json`; a.click(); URL.revokeObjectURL(a.href);
  };
  const rate = (v) => { setVote(v); try { localStorage.setItem(`atlas-vote-${data.request_id}`, v); } catch {} setToast("Thanks, saved in this browser"); };
  const suggestions = followUps(data.understanding);
  return (
    <Paper variant="outlined" sx={{p: {xs: 2.5, md: 4}, minWidth: 0, borderRadius: 5, borderColor: "primary.main", position: "relative", overflow: "hidden"}}>
      <Box aria-hidden="true" sx={{position: "absolute", inset: 0, background: (t) => `radial-gradient(600px 220px at 0% 0%, ${t.palette.primary.main}22, transparent)`, pointerEvents: "none"}} />
      <Stack direction={{xs: "column", sm: "row"}} spacing={3} sx={{alignItems: {sm: "flex-start"}, position: "relative"}} >
        {!quiet && <Gauge value={data.confidence} />}
        <Box sx={{flex: 1, minWidth: 0}}>
          <Stack direction="row" spacing={1}  sx={{alignItems: "center", rowGap: 1, flexWrap: "wrap", mb: 1.5}}>
            <Typography variant="h5" component="h2" ref={headingRef} tabIndex={-1} sx={{outline: "none", mr: 1}}>Answer</Typography>
            {data.served_from_cache && <Chip size="small" color="secondary" icon={<Bolt />} label={`instant · cached ${Math.round(data.cache_age_s)} s ago`} />}
            {data.degraded && <Chip size="small" color="warning" label="degraded" />}
            <Chip size="small" variant="outlined" label={ms(data.latency_ms)} />
          </Stack>
          <Typography sx={{whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontSize: "1.08rem", lineHeight: 1.75}}><Cited text={data.answer} citations={data.citations} onCite={onCite} /></Typography>
          {b.key === "low" && !quiet && <Alert severity="warning" sx={{mt: 2}}>Treat this with caution: the evidence behind it was thin or contradictory.</Alert>}
          {data.warnings?.map((w) => <Alert key={w} severity="info" sx={{mt: 1.5}}>{w}</Alert>)}
          <Stack direction="row" spacing={0.5}  sx={{alignItems: "center", mt: 2.5}}>
            <Tooltip title="Copy answer with sources"><IconButton onClick={copy} aria-label="Copy answer"><ContentCopy /></IconButton></Tooltip>
            <Tooltip title="Download the full response as JSON"><IconButton onClick={exportJson} aria-label="Export JSON"><Download /></IconButton></Tooltip>
            <Box sx={{flex: 1}} />
            <Typography variant="caption" color="text.secondary" sx={{mr: 1}}>Was this useful?</Typography>
            <IconButton aria-label="Useful" aria-pressed={vote === "up"} color={vote === "up" ? "primary" : "default"} onClick={() => rate("up")}><ThumbUp /></IconButton>
            <IconButton aria-label="Not useful" aria-pressed={vote === "down"} color={vote === "down" ? "error" : "default"} onClick={() => rate("down")}><ThumbDown /></IconButton>
          </Stack>
          {suggestions.length > 0 && <Box sx={{mt: 2, pt: 2, borderTop: 1, borderColor: "divider"}}>
            <Typography variant="overline" color="text.secondary">Keep exploring</Typography>
            <Stack direction="row" spacing={1} sx={{rowGap: 1, flexWrap: "wrap", mt: 0.5}}>{suggestions.map((s) => <Chip key={s} clickable variant="outlined" color="primary" label={s} onClick={() => onAsk(s)} sx={{height: "auto", maxWidth: "100%", "& .MuiChip-label": {whiteSpace: "normal", py: 0.6}}} />)}</Stack>
          </Box>}
        </Box>
      </Stack>
      <Snackbar open={!!toast} autoHideDuration={2200} onClose={() => setToast("")} message={toast} />
    </Paper>
  );
}
