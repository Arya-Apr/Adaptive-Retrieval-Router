"use client";
import {useMemo, useState} from "react";
import {AnimatePresence, motion} from "framer-motion";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Collapse from "@mui/material/Collapse";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Select from "@mui/material/Select";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import OpenInNew from "@mui/icons-material/OpenInNewRounded";
import {EXPERTS, SOURCES, pct, safeUrl} from "../lib/format";

export default function Sources({citations, highlight}) {
  const [filter, setFilter] = useState("all");
  const [sort, setSort] = useState("order");
  const [open, setOpen] = useState({});
  const groups = useMemo(() => ["all", ...new Set(citations.map((c) => c.source))], [citations]);
  const shown = useMemo(() => {
    const list = citations.filter((c) => filter === "all" || c.source === filter);
    return sort === "relevance" ? [...list].sort((a, b) => (b.score ?? -1) - (a.score ?? -1)) : list;
  }, [citations, filter, sort]);
  if (!citations.length) return <Typography color="text.secondary">This answer has no sources.</Typography>;
  return (
    <Box>
      <Stack direction="row" spacing={1}  sx={{alignItems: "center", rowGap: 1, flexWrap: "wrap", mb: 2}}>
        {groups.map((g) => <Chip key={g} clickable color={filter === g ? "primary" : "default"} variant={filter === g ? "filled" : "outlined"} onClick={() => setFilter(g)}
          label={g === "all" ? `All (${citations.length})` : `${SOURCES[g] || g} (${citations.filter((c) => c.source === g).length})`} />)}
        <Box sx={{flex: 1}} />
        <Select size="small" value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort sources"><MenuItem value="order">Citation order</MenuItem><MenuItem value="relevance">Relevance</MenuItem></Select>
      </Stack>
      <Stack spacing={1.2}>
        <AnimatePresence initial={false}>
          {shown.map((c) => { const href = safeUrl(c.url), lit = highlight === c.id; return (
            <Paper key={c.id} id={`src-${c.id}`} component={motion.div} layout initial={{opacity: 0, y: 12}} animate={{opacity: 1, y: 0}} exit={{opacity: 0}} variant="outlined"
              sx={{p: 2, borderRadius: 3, borderColor: lit ? "primary.main" : "divider", boxShadow: lit ? (t) => `0 0 0 3px ${t.palette.primary.main}44` : "none", transition: "box-shadow .3s,border-color .3s"}}>
              <Stack direction="row" spacing={1.5} sx={{alignItems: "flex-start"}}>
                <Box sx={{width: 28, height: 28, borderRadius: 1.5, display: "grid", placeItems: "center", fontWeight: 800, fontSize: 13, bgcolor: "action.selected", color: "primary.main", flexShrink: 0}}>{c.id}</Box>
                <Box sx={{flex: 1, minWidth: 0}}>
                  <Typography sx={{fontWeight: 700, overflowWrap: "anywhere"}}>{href ? <Link href={href} target="_blank" rel="noreferrer" underline="hover">{c.title} <OpenInNew sx={{fontSize: 14, verticalAlign: -2}} /></Link> : c.title}</Typography>
                  <Stack direction="row" spacing={0.7} sx={{rowGap: 0.7, flexWrap: "wrap", mt: 0.7}}>
                    <Chip size="small" variant="outlined" label={SOURCES[c.source] || c.source} />
                    <Chip size="small" variant="outlined" sx={{color: EXPERTS[c.expert]?.color, borderColor: EXPERTS[c.expert]?.color}} label={`${c.expert} expert`} />
                    {c.score != null && <Chip size="small" variant="outlined" label={`relevance ${pct(c.score)}%`} />}
                  </Stack>
                  {c.snippet && <><Collapse in={!!open[c.id]} collapsedSize={42}><Typography variant="body2" color="text.secondary" sx={{mt: 1, overflowWrap: "anywhere"}}>{c.snippet}</Typography></Collapse>
                    {c.snippet.length > 120 && <Link component="button" variant="caption" onClick={() => setOpen((o) => ({...o, [c.id]: !o[c.id]}))}>{open[c.id] ? "Show less" : "Show more"}</Link>}</>}
                </Box>
              </Stack>
            </Paper>); })}
        </AnimatePresence>
      </Stack>
    </Box>
  );
}
