"use client";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AutoFix from "@mui/icons-material/AutoFixHighRounded";
import {INTENTS} from "../lib/format";

function Row({k, children}) {
  return <Box sx={{display: "grid", gridTemplateColumns: {xs: "1fr", sm: "130px 1fr"}, gap: {xs: 0.5, sm: 2}, py: 1.2, borderTop: 1, borderColor: "divider"}}>
    <Typography variant="overline" color="text.secondary" sx={{lineHeight: 2}}>{k}</Typography><Box>{children}</Box></Box>;
}

export default function Understanding({u, adjusted, query}) {
  if (!u) return null;
  const [label, blurb] = INTENTS[u.intent] || [u.intent, ""];
  return (
    <Paper variant="outlined" sx={{p: {xs: 2, md: 3}, borderRadius: 4}}>
      <Stack direction="row"  spacing={1} sx={{alignItems: "center", mb: 1}}><AutoFix color="primary" /><Typography variant="h6">How your question was understood</Typography></Stack>
      <Typography variant="body2" color="text.secondary" sx={{mb: 1.5}}>A deterministic language step runs before routing: no model call, microseconds.</Typography>
      <Row k="Intent"><Chip color="primary" label={label} /> <Typography variant="body2" component="span" color="text.secondary" sx={{ml: 1}}>{blurb} · {Math.round((u.confidence || 0) * 100)}% signal agreement</Typography></Row>
      <Row k="Topics">{u.topics?.length ? <Stack direction="row" spacing={0.8} sx={{rowGap: 0.8, flexWrap: "wrap"}}>{u.topics.map((t) => <Chip key={t} variant="outlined" color="secondary" label={t} />)}</Stack> : <Typography color="text.secondary">No Azure service recognised</Typography>}</Row>
      {u.symbols?.length > 0 && <Row k="Code symbols"><Stack direction="row" spacing={0.8} sx={{rowGap: 0.8, flexWrap: "wrap"}}>{u.symbols.map((s) => <Chip key={s} size="small" label={s} sx={{fontFamily: "monospace"}} />)}</Stack></Row>}
      <Row k="Search query">
        <Typography sx={{fontFamily: "monospace", fontSize: 14, p: 1, borderRadius: 1.5, bgcolor: "action.hover", overflowWrap: "anywhere"}}>{u.search_query || query}</Typography>
        {u.search_query && u.search_query !== query && <Typography variant="caption" color="text.secondary">Rewritten from your wording: filler removed, intent words added.</Typography>}
      </Row>
      {u.corrections?.length > 0 && <Row k="Typos fixed">{u.corrections.map((c) => <Chip key={c.from} size="small" sx={{mr: 0.5}} label={`${c.from} → ${c.to}`} />)}</Row>}
      {adjusted && <Row k="Routing override"><Typography variant="body2" color="warning.main">{adjusted}</Typography></Row>}
    </Paper>
  );
}
