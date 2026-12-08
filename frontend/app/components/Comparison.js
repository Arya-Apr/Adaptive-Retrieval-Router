"use client";
import {useState} from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import OpenInNew from "@mui/icons-material/OpenInNewRounded";
import Cited from "./Cited";
import {PROVIDERS, SOURCES, ms, pct, safeUrl} from "../lib/format";

const STATUS = {
  ok: null,
  degraded: ["warning", "from search results only"],
  timeout: ["warning", "timed out"],
  error: ["error", "could not be produced"],
  unavailable: ["default", "not set up"],
};

function Card({card}) {
  const [lit, setLit] = useState(null);
  const p = PROVIDERS[card.provider], st = STATUS[card.status];
  const onCite = (id) => {
    setLit(id);
    document.getElementById(`cmp-${card.provider}-${id}`)?.scrollIntoView({behavior: "smooth", block: "nearest"});
    setTimeout(() => setLit(null), 2200);
  };
  const empty = !card.answer.trim();
  return (
    <Paper variant="outlined" component="article" aria-label={`${p.label}: ${card.service}`}
      sx={{p: 2.5, borderRadius: 4, minWidth: 0, display: "flex", flexDirection: "column", gap: 1.5, borderTop: 4, borderTopColor: p.color, borderStyle: card.status === "unavailable" ? "dashed" : "solid",
        borderTopStyle: "solid", transition: "transform .4s cubic-bezier(.22,1,.36,1), box-shadow .4s", "&:hover": {transform: "translateY(-3px)", boxShadow: `0 18px 38px -24px ${p.color}`}}}>
      <Stack direction="row" spacing={1} sx={{alignItems: "center", flexWrap: "wrap", rowGap: 0.8}}>
        <Chip size="small" label={p.label} sx={{fontWeight: 800, bgcolor: p.color + "33"}} />
        {st && <Chip size="small" color={st[0]} variant="outlined" label={st[1]} />}
        <Box sx={{flex: 1}} />
        {card.status !== "unavailable" && <Typography variant="caption" color="text.secondary" sx={{fontVariantNumeric: "tabular-nums"}}>{ms(card.latency_ms)}</Typography>}
      </Stack>
      <Typography variant="h6" component="h4" sx={{lineHeight: 1.25}}>{card.service}</Typography>

      {empty
        ? <Typography variant="body2" color="text.secondary">{card.status === "unavailable" ? "This cloud's documentation is not enabled on the server, so there is nothing to show yet." : "No answer could be written for this cloud."}</Typography>
        : <Typography sx={{whiteSpace: "pre-wrap", overflowWrap: "anywhere", lineHeight: 1.7, fontSize: "0.98rem"}}><Cited text={card.answer} citations={card.citations} onCite={onCite} /></Typography>}
      {card.warnings.map((w) => <Alert key={w} severity={card.status === "unavailable" ? "info" : "warning"} sx={{py: 0, borderRadius: 2}}>{w}</Alert>)}

      {card.citations.length > 0 && (
        <Stack spacing={0.6}>
          {card.citations.map((c) => {
            const href = safeUrl(c.url);
            return (
              <Box key={c.id} id={`cmp-${card.provider}-${c.id}`} sx={{display: "flex", gap: 1, alignItems: "baseline", p: 0.6, borderRadius: 1.5, bgcolor: lit === c.id ? "action.selected" : "transparent", transition: "background-color .3s"}}>
                <Box sx={{minWidth: 20, textAlign: "center", fontWeight: 800, fontSize: 12, color: "primary.main"}}>{c.id}</Box>
                <Typography variant="body2" sx={{overflowWrap: "anywhere", minWidth: 0}}>
                  {href ? <Link href={href} target="_blank" rel="noreferrer" underline="hover">{c.title} <OpenInNew sx={{fontSize: 13, verticalAlign: -2}} /></Link> : c.title}
                  <Typography component="span" variant="caption" color="text.secondary"> · {SOURCES[c.source] || c.source}</Typography>
                </Typography>
              </Box>
            );
          })}
        </Stack>
      )}
      {card.note && (
        <Typography variant="caption" color="text.secondary" sx={{p: 1.2, borderRadius: 2, bgcolor: "action.hover"}}>
          <b>Mapping note</b> (curated, not from the documentation): {card.note}
        </Typography>
      )}
      <Box sx={{flex: 1}} />
      {card.status !== "unavailable" && <Stack direction="row" spacing={1} sx={{alignItems: "center", flexWrap: "wrap", rowGap: 0.6}}>
        {card.confidence > 0 && <Chip size="small" variant="outlined" label={`confidence ${pct(card.confidence)}%`} />}
        {card.query && <Tooltip title={`Searched ${p.docs} for: ${card.query}`}><Chip size="small" variant="outlined" label={`searched: ${card.query}`} sx={{maxWidth: "100%", "& .MuiChip-label": {overflow: "hidden", textOverflow: "ellipsis"}}} /></Tooltip>}
      </Stack>}
    </Paper>
  );
}

/** "How the same job is done on the other clouds": the comparator agent's cards, with the service mapping on top. */
export default function Comparison({comparison}) {
  if (!comparison) return null;
  const asked = new Set((comparison.asked || []).map((a) => a.provider));
  return (
    <Box>
      <Stack direction="row" spacing={1} sx={{alignItems: "center", flexWrap: "wrap", rowGap: 1, mb: 2}}>
        {comparison.concept && <Chip color="primary" label={comparison.concept} />}
        {Object.entries(comparison.services || {}).map(([pid, svc]) => {
          const p = PROVIDERS[pid];
          return <Chip key={pid} variant={asked.has(pid) ? "filled" : "outlined"} label={`${p.label}: ${svc}${asked.has(pid) ? " (your question)" : ""}`}
            sx={{fontWeight: asked.has(pid) ? 800 : 500, bgcolor: asked.has(pid) ? p.color + "33" : undefined, borderColor: p.color}} />;
        })}
        <Chip size="small" variant="outlined" label={comparison.trigger === "requested" ? "you asked for this" : "automatic"} />
        {comparison.cards.length > 0 && <Chip size="small" variant="outlined" label={`ran alongside the answer · ${ms(comparison.latency_ms)}`} />}
      </Stack>
      {comparison.note && <Alert severity="info" sx={{borderRadius: 3}}>{comparison.note}</Alert>}
      <Box sx={{display: "grid", gap: 2.5, gridTemplateColumns: {xs: "minmax(0,1fr)", md: `repeat(${Math.min(Math.max(comparison.cards.length, 1), 3)},minmax(0,1fr))`}}}>
        {comparison.cards.map((c) => <Card key={c.provider} card={c} />)}
      </Box>
      {comparison.cards.length > 0 && <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: 2}}>
        Each card is written from that cloud's own documentation, by the same model, and can be wrong or partial: check the linked source. Services are matched from a hand-made list; equivalents are rarely identical.
      </Typography>}
    </Box>
  );
}
