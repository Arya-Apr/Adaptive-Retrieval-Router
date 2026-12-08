"use client";
import {useCallback, useMemo, useRef, useState} from "react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import {Reveal} from "./motion";
import AnswerCard from "./AnswerCard";
import Understanding from "./Understanding";
import Routing from "./Routing";
import Pipeline from "./Pipeline";
import Experts from "./Experts";
import Sources from "./Sources";
import Comparison from "./Comparison";
import SectionNav from "./SectionNav";
import {SOURCES, pct, safeUrl} from "../lib/format";

function Section({id, title, subtitle, children}) {
  return (
    <Box id={id} component="section" sx={{scrollMarginTop: 96}}>
      <Reveal>
        <Typography variant="h4" component="h3" sx={{mb: 0.5}}>{title}</Typography>
        {subtitle && <Typography color="text.secondary" sx={{mb: 2.5}}>{subtitle}</Typography>}
      </Reveal>
      {children}
    </Box>
  );
}

export function AskResult({data, trace, onAsk, headingRef}) {
  const [highlight, setHighlight] = useState(null);
  const [openExpert, setOpenExpert] = useState(null);
  const timer = useRef();
  const onCite = useCallback((id) => {
    setHighlight(id);
    document.getElementById(`src-${id}`)?.scrollIntoView({behavior: "smooth", block: "center"});
    clearTimeout(timer.current); timer.current = setTimeout(() => setHighlight(null), 2500);
  }, []);
  const onExpert = useCallback((name) => { setOpenExpert(name); setTimeout(() => document.getElementById(`expert-${name}`)?.scrollIntoView({behavior: "smooth", block: "center"}), 60); }, []);
  const quiet = data.experts.length === 0;
  const hasCompare = !!data.comparison;
  const sections = useMemo(() => [{id: "answer", label: "Answer"}, ...(hasCompare ? [{id: "compare", label: "Other clouds"}] : []), {id: "understanding", label: "Understanding"}, {id: "routing", label: "Routing and timing"},
    ...(quiet ? [] : [{id: "experts", label: "Experts"}, {id: "sources", label: "Sources"}])], [quiet, hasCompare]);
  return (
    <Box sx={{display: "grid", gridTemplateColumns: {xs: "minmax(0,1fr)", lg: "200px minmax(0,1fr)"}, gap: {lg: 5}, mt: 5}}>
      <SectionNav sections={sections} />
      <Stack spacing={7} sx={{minWidth: 0}}>
        <Box id="answer" sx={{scrollMarginTop: 96}}><Reveal y={20}><AnswerCard data={data} onCite={onCite} onAsk={onAsk} headingRef={headingRef} /></Reveal></Box>
        {hasCompare && <Section id="compare" title="The same job on other clouds" subtitle="Equivalent services, each explained from its own cloud's documentation."><Comparison comparison={data.comparison} /></Section>}
        <Section id="understanding" title="Understanding" subtitle="What the system took your question to mean before any model ran."><Reveal><Understanding u={data.understanding} adjusted={data.gate?.adjusted} query={data.query} /></Reveal></Section>
        <Section id="routing" title="Routing and timing" subtitle="Which experts were chosen, and how long each stage took.">
          <Box sx={{display: "grid", gap: 3, gridTemplateColumns: {xs: "minmax(0,1fr)", md: "minmax(0,5fr) minmax(0,7fr)"}}}>
            <Reveal><Routing gate={data.gate} onExpert={onExpert} /></Reveal>
            <Reveal delay={0.1}><Pipeline data={data} trace={trace} /></Reveal>
          </Box>
        </Section>
        {!quiet && <Section id="experts" title="Experts" subtitle="Each expert's own answer, confidence, sources and step log. Open one to see how it worked."><Experts experts={data.experts} expanded={openExpert} onExpand={setOpenExpert} onCite={onCite} /></Section>}
        {!quiet && <Section id="sources" title="Sources" subtitle="Every citation in the answer. Filter, sort, or click a [n] chip in the answer to land here."><Reveal><Sources citations={data.citations} highlight={highlight} /></Reveal></Section>}
      </Stack>
    </Box>
  );
}

export function SearchResult({data, headingRef}) {
  return (
    <Box sx={{mt: 5, maxWidth: 900, mx: "auto"}}>
      <Reveal>
        <Stack direction="row" spacing={1}  sx={{alignItems: "center", rowGap: 1, flexWrap: "wrap", mb: 2}}>
          <Typography variant="h5" component="h2" ref={headingRef} tabIndex={-1} sx={{outline: "none", mr: 1}}>{data.results.length} results</Typography>
          <Chip label={`route: ${data.decision.route}`} /><Chip variant="outlined" label={`retrieval confidence ${pct(data.retrieval_confidence)}%`} />
          {data.cache_hit && <Chip color="secondary" label="cached route" />}
        </Stack>
        <Typography color="text.secondary" sx={{mb: 3}}>{data.decision.reasoning}</Typography>
      </Reveal>
      <Stack spacing={1.5}>
        {data.results.map((r, i) => { const href = r.url && safeUrl(r.url); return (
          <Reveal key={r.document_id} delay={Math.min(i * 0.05, 0.3)} y={16}>
            <Paper variant="outlined" sx={{p: 2.5, borderRadius: 3}}>
              <Typography variant="caption" color="text.secondary" sx={{fontFamily: "monospace"}}>{SOURCES[r.source] || r.source} · {r.retrieval_method}{r.metadata?.version ? ` · ${r.metadata.version}` : ""}</Typography>
              <Typography variant="h6" sx={{overflowWrap: "anywhere"}}>{href ? <Link href={href} target="_blank" rel="noreferrer" underline="hover">{r.title}</Link> : r.title}</Typography>
              <Typography color="text.secondary" sx={{overflowWrap: "anywhere"}}>{r.snippet}</Typography>
            </Paper>
          </Reveal>); })}
      </Stack>
    </Box>
  );
}
