"use client";
import {useMemo, useState} from "react";
import {AnimatePresence, motion} from "framer-motion";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Collapse from "@mui/material/Collapse";
import FormControlLabel from "@mui/material/FormControlLabel";
import InputAdornment from "@mui/material/InputAdornment";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Select from "@mui/material/Select";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import OpenInNew from "@mui/icons-material/OpenInNewRounded";
import SearchIcon from "@mui/icons-material/SearchRounded";
import {EXPERTS, SOURCES, pct, safeUrl} from "../lib/format";

const SOURCE_ORDER = Object.keys(SOURCES);  // Installed SDK, then Azure, AWS, Google Cloud: the same order everywhere in the app
const sourceIndex = (s) => { const i = SOURCE_ORDER.indexOf(s); return i < 0 ? SOURCE_ORDER.length : i; };
const SORTS = {
  order: {label: "Citation order", note: "The order of the [n] numbers in the answer."},
  rank: {label: "Best search hit first", note: "Each cloud's first search result before its second, and so on: the best hit of every cloud side by side."},
  relevance: {label: "Relevance score", note: "Highest score first. Only SDK sources have a score."},
  cloud: {label: "Cloud", note: "Grouped by where the page comes from."},
  expert: {label: "Expert", note: "Grouped by the expert that found it."},
  title: {label: "Title A to Z", note: "Alphabetical."},
};
const cmp = {
  order: (a, b) => a.id - b.id,
  rank: (a, b) => (a.rank ?? 99) - (b.rank ?? 99) || sourceIndex(a.source) - sourceIndex(b.source) || a.id - b.id,
  relevance: (a, b) => (b.score ?? -1) - (a.score ?? -1) || a.id - b.id,
  cloud: (a, b) => sourceIndex(a.source) - sourceIndex(b.source) || a.id - b.id,
  expert: (a, b) => a.expert.localeCompare(b.expert) || sourceIndex(a.source) - sourceIndex(b.source) || a.id - b.id,
  title: (a, b) => a.title.localeCompare(b.title) || a.id - b.id,
};

function SourceCard({c, lit, open, toggle}) {
  const href = safeUrl(c.url);
  return (
    <Paper id={`src-${c.id}`} component={motion.div} layout initial={{opacity: 0, y: 12}} animate={{opacity: 1, y: 0}} exit={{opacity: 0}} variant="outlined"
      sx={{p: 2, borderRadius: 3, borderColor: lit ? "primary.main" : "divider", boxShadow: lit ? (t) => `0 0 0 3px ${t.palette.primary.main}44` : "none", transition: "box-shadow .3s,border-color .3s"}}>
      <Stack direction="row" spacing={1.5} sx={{alignItems: "flex-start"}}>
        <Box sx={{width: 28, height: 28, borderRadius: 1.5, display: "grid", placeItems: "center", fontWeight: 800, fontSize: 13, bgcolor: "action.selected", color: "primary.main", flexShrink: 0}}>{c.id}</Box>
        <Box sx={{flex: 1, minWidth: 0}}>
          <Typography sx={{fontWeight: 700, overflowWrap: "anywhere"}}>{href ? <Link href={href} target="_blank" rel="noreferrer" underline="hover">{c.title} <OpenInNew sx={{fontSize: 14, verticalAlign: -2}} /></Link> : c.title}</Typography>
          <Stack direction="row" spacing={0.7} sx={{rowGap: 0.7, flexWrap: "wrap", mt: 0.7}}>
            <Chip size="small" variant="outlined" label={SOURCES[c.source] || c.source} />
            <Chip size="small" variant="outlined" sx={{color: EXPERTS[c.expert]?.color, borderColor: EXPERTS[c.expert]?.color}} label={`${c.expert} expert`} />
            {c.score != null && <Chip size="small" variant="outlined" label={`relevance ${pct(c.score)}%`} />}
            {c.rank != null && <Chip size="small" variant="outlined" label={`#${c.rank} in its search`} title="Position in that cloud's own documentation search. Documentation servers return results in order but give no score." />}
          </Stack>
          {c.snippet && <><Collapse in={!!open} collapsedSize={42}><Typography variant="body2" color="text.secondary" sx={{mt: 1, overflowWrap: "anywhere"}}>{c.snippet}</Typography></Collapse>
            {c.snippet.length > 120 && <Link component="button" variant="caption" onClick={toggle}>{open ? "Show less" : "Show more"}</Link>}</>}
        </Box>
      </Stack>
    </Paper>
  );
}

export default function Sources({citations, highlight}) {
  const [filter, setFilter] = useState("all");
  const [expert, setExpert] = useState("all");
  const [text, setText] = useState("");
  const [sort, setSort] = useState("order");
  const [group, setGroup] = useState(false);
  const [open, setOpen] = useState({});
  const sources = useMemo(() => [...new Set(citations.map((c) => c.source))].sort((a, b) => sourceIndex(a) - sourceIndex(b)), [citations]);
  const experts = useMemo(() => [...new Set(citations.map((c) => c.expert))], [citations]);
  const has = useMemo(() => ({score: citations.some((c) => c.score != null), rank: citations.some((c) => c.rank != null)}), [citations]);
  const effective = (sort === "relevance" && !has.score) || (sort === "rank" && !has.rank) ? "order" : sort;
  const needle = text.trim().toLowerCase();
  const shown = useMemo(() => citations
    .filter((c) => (filter === "all" || c.source === filter) && (expert === "all" || c.expert === expert)
      && (!needle || `${c.title} ${c.snippet || ""}`.toLowerCase().includes(needle)))
    .sort(cmp[effective]), [citations, filter, expert, needle, effective]);
  const groups = useMemo(() => (group ? sources.map((s) => [s, shown.filter((c) => c.source === s)]).filter(([, l]) => l.length) : [[null, shown]]), [group, sources, shown]);
  const active = filter !== "all" || expert !== "all" || needle || sort !== "order" || group;
  const reset = () => { setFilter("all"); setExpert("all"); setText(""); setSort("order"); setGroup(false); };
  if (!citations.length) return <Typography color="text.secondary">This answer has no sources.</Typography>;
  const count = (key, v) => citations.filter((c) => c[key] === v).length;
  return (
    <Box>
      <Stack spacing={1.4} sx={{mb: 2}}>
        <Stack direction="row" spacing={1} role="group" aria-label="Filter by source" sx={{alignItems: "center", rowGap: 1, flexWrap: "wrap"}}>
          <Typography variant="caption" color="text.secondary" sx={{minWidth: 52}}>Source</Typography>
          {["all", ...sources].map((g) => <Chip key={g} clickable color={filter === g ? "primary" : "default"} variant={filter === g ? "filled" : "outlined"} onClick={() => setFilter(g)}
            label={g === "all" ? `All (${citations.length})` : `${SOURCES[g] || g} (${count("source", g)})`} aria-pressed={filter === g} />)}
        </Stack>
        {experts.length > 1 && (
          <Stack direction="row" spacing={1} role="group" aria-label="Filter by expert" sx={{alignItems: "center", rowGap: 1, flexWrap: "wrap"}}>
            <Typography variant="caption" color="text.secondary" sx={{minWidth: 52}}>Expert</Typography>
            {["all", ...experts].map((e) => <Chip key={e} clickable size="small" color={expert === e ? "primary" : "default"} variant={expert === e ? "filled" : "outlined"} onClick={() => setExpert(e)}
              label={e === "all" ? "All" : `${EXPERTS[e]?.label || e} (${count("expert", e)})`} aria-pressed={expert === e} />)}
          </Stack>
        )}
        <Stack direction="row" spacing={1.5} sx={{alignItems: "center", rowGap: 1, flexWrap: "wrap"}}>
          <TextField size="small" value={text} onChange={(e) => setText(e.target.value)} placeholder="Search titles and text" sx={{flex: "1 1 220px", minWidth: 0}}
            slotProps={{input: {startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment>}, htmlInput: {maxLength: 100, "aria-label": "Search sources"}}} />
          <Select size="small" value={effective} onChange={(e) => setSort(e.target.value)} SelectDisplayProps={{"aria-label": "Sort sources"}} sx={{minWidth: 200}}>
            {Object.entries(SORTS).map(([k, v]) => {
              const off = (k === "relevance" && !has.score) || (k === "rank" && !has.rank);
              return <MenuItem key={k} value={k} disabled={off}>{v.label}{off ? " (not available)" : ""}</MenuItem>;
            })}
          </Select>
          {sources.length > 1 && <FormControlLabel control={<Switch size="small" checked={group} onChange={(e) => setGroup(e.target.checked)} />} label="Group by cloud" slotProps={{typography: {variant: "body2"}}} sx={{mr: 0}} />}
          {active && <Link component="button" variant="body2" onClick={reset}>Reset</Link>}
        </Stack>
        <Typography variant="caption" color="text.secondary" aria-live="polite">
          Showing {shown.length} of {citations.length}. {SORTS[effective].note}
          {!has.score && " Documentation sources return results in order but give no relevance score, so none is shown; “Best search hit first” compares them fairly across clouds."}
        </Typography>
      </Stack>
      {shown.length === 0 && <Typography color="text.secondary">No source matches these filters.{" "}<Link component="button" onClick={reset}>Reset</Link></Typography>}
      <Stack spacing={1.2}>
        <AnimatePresence initial={false}>
          {groups.map(([s, list]) => (
            <Box key={s || "all"} component="section" aria-label={s ? SOURCES[s] || s : undefined}>
              {s && <Typography variant="overline" color="text.secondary" sx={{display: "block", mt: 1}}>{SOURCES[s] || s} · {list.length}</Typography>}
              <Stack spacing={1.2}>
                {list.map((c) => <SourceCard key={c.id} c={c} lit={highlight === c.id} open={open[c.id]} toggle={() => setOpen((o) => ({...o, [c.id]: !o[c.id]}))} />)}
              </Stack>
            </Box>
          ))}
        </AnimatePresence>
      </Stack>
    </Box>
  );
}
