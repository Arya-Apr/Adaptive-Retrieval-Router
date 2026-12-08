"use client";
import NextLink from "next/link";
import Box from "@mui/material/Box";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Container from "@mui/material/Container";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import ExpandMore from "@mui/icons-material/ExpandMoreRounded";
import MonitorHeart from "@mui/icons-material/MonitorHeartRounded";
import Cloud from "@mui/icons-material/CloudRounded";
import Search from "@mui/icons-material/ManageSearchRounded";
import AltRoute from "@mui/icons-material/AltRouteRounded";
import Bolt from "@mui/icons-material/BoltRounded";
import Memory from "@mui/icons-material/MemoryRounded";
import ArrowForward from "@mui/icons-material/ArrowForwardRounded";
import Header, {useHealth} from "../Header";
import ErrorBoundary from "../ErrorBoundary";
import SectionNav from "../SectionNav";
import {Reveal, ScrollProgress} from "../motion";
import Journey from "./Journey";
import {CacheDemo, CloudsDemo, GateDemo, RetrievalDemo, SpeedDemo, StatusDemo} from "./Demos";
import {GLOSSARY, liveValues} from "../../lib/guide";

const C = {clouds: "#4da3ff", status: "#2dd4a8", retrieval: "#6f7cff", gate: "#ffb454", speed: "#ff8fa3", cache: "#8d99ff"};

/** One section per thing the old header chips showed. `chip` is the exact text that used to be in the header. */
const SECTIONS = [
  {
    id: "status", icon: MonitorHeart, title: "Backend status", chip: "online",
    lead: "The dot in the header tells you whether the page can reach the Atlas backend, the Python service that does the actual searching and answering. The page you are looking at is only the front end; it holds no knowledge of its own.",
    flow: ["Every 15 seconds the page asks the backend GET /health. The browser never calls the backend directly: Next.js forwards /api/* to it on port 8000.", "A reply means the API is up and its search index is loaded (the health reply also reports which retrieval, gate and cache settings are active, which is where the other four labels come from).", "No reply for a while turns the dot red and shows a banner. Your typed question is kept, and the page reconnects on its own."],
    options: [["Connecting", "First check, or retrying."], ["Online", "Backend answered. All features work."], ["Offline", "Backend unreachable. Start it on port 8000."]],
    current: (v) => v.status, where: "The pill in the header, and the banner at the top of the Ask page when offline.",
    demo: (v) => <StatusDemo current={v.status} />,
  },
  {
    id: "clouds", icon: Cloud, title: "Clouds: whose documentation is read", chip: "docs: Azure · AWS · Google Cloud",
    lead: "Atlas answers about Azure, AWS and Google Cloud. Each cloud publishes its own official documentation server, so Atlas reads the real, current pages of the cloud you ask about instead of answering from the model's memory. A smart router decides which clouds a question needs.",
    flow: ["The language step looks for evidence in your wording: a cloud name (“AWS”), a service only one cloud has (“S3”, “BigQuery”, “Key Vault”) or a code name (“boto3”, “gcloud”).", "One cloud is clearly meant: only its docs are read. Two or more are named: each is read and the answer compares them, with each cloud searched for its own product. None is named, or you asked for an equivalent: every available cloud is consulted.", "Clouds that cannot answer right now are skipped with a note when you named none. If you named one (or picked it with the chips under the question box), it is never swapped for another: the answer says what is wrong instead.", "The installed-SDK expert only knows Azure packages, so it is used for Azure questions only. For AWS and Google Cloud the answer comes from live documentation.", "The comparator agent then shows how the same job is done on the other clouds. A hand-made list matches equivalent services (SQS, Service Bus, Pub/Sub), and each other cloud gets a card: its own docs are searched for its own product, the best page is read, and one model call writes a short how-to. The cards run alongside the main answer, so a comparison adds roughly the time of one extra model call, plus a few extra model calls and searches. Auto/Always/Never under the question box controls it."],
    options: [["One cloud", "The wording clearly points at one cloud."], ["Comparison", "Two or more clouds named: each is read, the answer compares them."], ["All clouds", "No cloud named, or “what is the AWS equivalent of…”: all available clouds are read."], ["Your choice", "You picked clouds with the chips: that overrides the wording."]],
    current: (v) => v.clouds, where: "The “Clouds” row of “How your question was understood” shows the decision and the reasons. The status below shows which documentation servers are ready.",
    note: "Azure and AWS use their own public documentation servers. Google's official one needs credentials, so Atlas runs its own small server that reads Google Cloud's public documentation; it finds pages by their titles. Quality depends on each server's search: AWS sometimes returns a code-example page before the user guide, and the Google server can miss a page whose title does not share words with the question.",
    demo: (v, h) => <CloudsDemo docs={h?.docs} />,
  },
  {
    id: "retrieval", icon: Search, title: "Retrieval: how evidence is found", chip: "retrieval: hybrid + rerank",
    lead: "Before anything can be answered, the system has to find the few reference entries that matter among 256 indexed docstrings of the installed Azure SDK. “Hybrid + rerank” is the name of the way it does that: two different searches are combined, and a more careful model then re-orders the shortlist.",
    flow: ["BM25 keyword search (SQLite FTS5, with stemming) is unbeatable on exact names like a class or method, but blind to paraphrases.", "Vector search (BAAI/bge-small-en-v1.5 embeddings, stored in Qdrant) finds entries with the same meaning even when the words differ, but can miss exact identifiers.", "Reciprocal rank fusion merges the two top-20 lists: items both searches like rise to the top, with no score tuning needed.", "A cross-encoder reranker (ms-marco-MiniLM-L-6-v2) then reads your question together with each candidate and re-scores them. The top 5 go to the SDK expert."],
    options: [["Hybrid + rerank", "Default and strongest. Everything above."], ["Hybrid", "Both searches merged, no reranker."], ["Vector only", "Meaning only."], ["BM25 only", "Keywords only. Also the automatic fallback if the vector index is not ready: still works, weaker on paraphrases."]],
    current: (v) => v.retrieval, where: "The Sources panel of every answer, and the whole of “Classic search” mode. Results are cached for an hour.",
    demo: (v, h) => <RetrievalDemo live={h?.retrieval?.dense_ready === false ? "bm25" : h?.retrieval?.strategy} />,
  },
  {
    id: "gate", icon: AltRoute, title: "The gate: who works on your question", chip: "gate: finetuned",
    lead: "Atlas has three expert agents: an SDK expert (the installed Azure packages), a live-docs expert (current official docs of the clouds the router chose) and a synthesis expert (compares the two for Azure questions). Running all of them for every question would be slow and wasteful, so a gate scores each one for your question and only the best fit does any work. That is what “mixture of experts” means here.",
    flow: ["The gate gives each expert a score from 0 to 100%.", "If the best score is under 30%, no expert runs (small talk, off-topic).", "The best expert runs. A second one joins only if it also scores 50% or more. Synthesis, when it wins, runs alone and calls the other two itself.", "A rule-based safety net can override the gate. For example, a clear learning question can never be sent to “no expert”. The override is shown in the Routing panel when it happens."],
    options: [["Fine-tuned", "Qwen3-0.6B with a LoRA adapter, trained on 120 labelled questions to output the three scores. Fast, and its scores are trained probabilities. This is the default."], ["Prompted model", "A general model asked to score. Slower; its scores are its own estimates."], ["Rules", "Regex rules. The baseline, and the fallback if the others are unavailable."]],
    current: (v) => v.gate, where: "The Routing panel of every answer shows each expert's score against the 30% and 50% lines. Decisions are cached for 24 hours.",
    note: "On 28 hand-labelled routing questions the three gates picked the right experts for 24 (rules), 25 (prompted) and 26 (fine-tuned). That is a one-or-two question gap on a very small set, so it does not prove the fine-tuned gate is better.",
    demo: () => <GateDemo />,
  },
  {
    id: "speed", icon: Bolt, title: "Fast path: how experts use the model", chip: "fast path",
    lead: "Each activated expert has to turn evidence into prose using the language model. There are two ways to do that, and the label says which one this server is using.",
    flow: ["Fast path: plain code does the searching, the symbol checks and the page fetch, in order. The model is then called once, with a cap on its output length, to write the answer from that evidence.", "Tool loops (the original design): the model itself decides each step (search, read, search again…) and is called again after every tool result, three to five times per expert.", "On a local model the model calls are by far the slowest part, so cutting them from several to one roughly halves the wait."],
    options: [["Fast path", "One model call per expert. Default. Set AGENTS_FAST_PATH=false to turn it off."], ["Tool loops", "The model drives. More flexible, about 1.6 times slower in the measurements."]],
    current: (v) => v.speed, where: "The Experts panel lists each step with its time, and the “model vs tools” chart in Routing and timing shows the split.",
    note: "Measured on six questions only, and answer quality was checked by reading two answers, not with an evaluation set. The known trade-off: the live-docs expert reads the top-ranked page instead of letting the model choose among results.",
    demo: (v) => <SpeedDemo live={v.speed} />,
  },
  {
    id: "cache", icon: Memory, title: "Caching: not doing the same work twice", chip: "cache: L1+Redis",
    lead: "A new answer takes seconds because it needs searches and language-model calls. The same question a minute later does not need any of that, so finished work is remembered. “L1+Redis” says there are two layers of memory.",
    flow: ["L1 is the server's own memory: microseconds to read, private to one server process, and lost on restart.", "Redis is a separate store: a fraction of a millisecond to read, shared, and it survives backend restarts.", "Lookups go L1, then Redis, then real work; whatever is computed fills both.", "Cached: whole answers (1 hour if live docs were used, 24 hours if SDK-only), retrieval results (1 hour), gate decisions (24 hours), Microsoft Learn searches (1 hour) and pages (6 hours).", "Never cached: degraded answers, low-confidence answers (under 35%), and anything with a failed step. Cache keys include the index, gate, model, prompts and NLP version, so changing any of them makes old answers unreachable instead of stale.", "Two identical questions at the same moment share one computation, and if Redis dies the app skips it for 15 seconds after three failures instead of waiting on timeouts."],
    options: [["L1 + Redis", "Both layers. Default when Redis is running."], ["L1 only", "In-process only. Everything works; repeats are instant but forgotten on restart."], ["Off", "No caching."]],
    current: (v) => v.cache, where: "The “instant · cached” badge on an answer, and the cache hit-rate chart on the Dashboard.",
    demo: (v) => <CacheDemo live={v.cache} />,
  },
];

function Block({title, children}) {
  return <Box sx={{mt: 3}}><Typography variant="overline" color="text.secondary" sx={{display: "block", mb: 0.75}}>{title}</Typography>{children}</Box>;
}

function ConceptSection({s, v, health, k}) {
  const Icon = s.icon, color = C[s.id], cur = s.current(v);
  return (
    <Box component="section" id={s.id} aria-labelledby={`${s.id}-h`} sx={{scrollMarginTop: 90, py: {xs: 5, md: 9}, borderTop: 1, borderColor: "divider"}}>
      <Box sx={{display: "grid", gap: {xs: 3, lg: 6}, gridTemplateColumns: {xs: "minmax(0,1fr)", lg: "minmax(0,1fr) minmax(0,1.08fr)"}, alignItems: "start"}}>
        <Reveal>
          <Stack direction="row" spacing={1.5} sx={{alignItems: "center", mb: 2, flexWrap: "wrap", rowGap: 1}}>
            <Box sx={{width: 44, height: 44, borderRadius: 3, display: "grid", placeItems: "center", bgcolor: `${color}26`, color}}><Icon /></Box>
            <Box component="code" sx={{fontFamily: "monospace", fontSize: 13, px: 1.2, py: 0.5, borderRadius: 2, bgcolor: "action.hover", color: "text.secondary"}} title="What the header used to show">{s.chip}</Box>
            <ArrowForward sx={{color: "text.disabled", fontSize: 18}} aria-hidden="true" />
            <Chip size="small" label={`Right now: ${cur}`} sx={{bgcolor: `${color}33`, fontWeight: 700}} />
          </Stack>
          <Typography id={`${s.id}-h`} variant="h3" sx={{fontSize: {xs: "1.7rem", md: "2.3rem"}, mb: 1.5}}>{s.title}</Typography>
          <Typography color="text.secondary" sx={{fontSize: "1.05rem"}}>{s.lead}</Typography>
          <Block title="How it works in a request">
            <Box component="ol" sx={{m: 0, p: 0, listStyle: "none", display: "grid", gap: 1.25}}>
              {s.flow.map((f, i) => (
                <Box key={i} component="li" sx={{display: "flex", gap: 1.5}}>
                  <Box sx={{width: 24, height: 24, borderRadius: "50%", display: "grid", placeItems: "center", fontSize: 12, fontWeight: 800, bgcolor: `${color}26`, color: "text.primary", flexShrink: 0, mt: 0.1}}>{i + 1}</Box>
                  <Typography variant="body2" color="text.secondary" sx={{lineHeight: 1.65}}>{f}</Typography>
                </Box>
              ))}
            </Box>
          </Block>
          <Block title="What the options mean">
            <Stack spacing={0.9}>
              {s.options.map(([name, text]) => {
                const on = name === cur;
                return (
                  <Box key={name} sx={{display: "flex", gap: 1.25, p: 1.25, borderRadius: 2.5, border: 1, borderColor: on ? color : "divider", bgcolor: on ? `${color}14` : "transparent", transition: "border-color .4s, background-color .4s"}}>
                    <Typography variant="body2" sx={{fontWeight: 750, minWidth: {xs: 92, sm: 118}, flexShrink: 0}}>{name}</Typography>
                    <Typography variant="body2" component="div" color="text.secondary" sx={{minWidth: 0}}>{text}{on && <Chip size="small" label="current" color="primary" sx={{ml: 1, height: 20}} />}</Typography>
                  </Box>
                );
              })}
            </Stack>
          </Block>
          <Block title="Where you can see it"><Typography variant="body2" color="text.secondary">{s.where}</Typography></Block>
          {s.note && <Typography variant="caption" color="text.secondary" sx={{display: "block", mt: 2, p: 1.5, borderRadius: 2.5, bgcolor: "action.hover"}}><b>Worth knowing.</b> {s.note}</Typography>}
        </Reveal>
        <Reveal delay={0.1} sx={{minWidth: 0}}><ErrorBoundary>{s.demo(v, health)}</ErrorBoundary></Reveal>
      </Box>
    </Box>
  );
}

export default function SystemGuide() {
  const health = useHealth();
  const v = liveValues(health);
  const nav = [...SECTIONS.map((s) => ({id: s.id, label: s.title.split(":")[0]})), {id: "glossary", label: "Glossary"}];
  return (
    <>
      <ScrollProgress />
      <Header tab="system" health={health} />
      <Container maxWidth="lg" component="main" sx={{pb: 10}}>
        <Box sx={{pt: {xs: 6, md: 10}, pb: {xs: 4, md: 6}}}>
          <Reveal>
            <Typography variant="overline" color="text.secondary">How Atlas works</Typography>
            <Typography variant="h1" sx={{fontSize: {xs: "2.4rem", md: "4rem"}, maxWidth: 880, mt: 1}}>
              What the system is doing, <Box component="span" sx={{background: "linear-gradient(90deg,#8d99ff,#2dd4a8 60%,#ffb454)", WebkitBackgroundClip: "text", backgroundClip: "text", color: "transparent"}}>in plain words.</Box>
            </Typography>
            <Typography color="text.secondary" sx={{mt: 2.5, maxWidth: 720, fontSize: {xs: "1.02rem", md: "1.2rem"}}}>
              Six settings decide where an answer comes from, and how fast and how well it arrives. Each has a live value from the running backend, an explanation, and something you can play with.
            </Typography>
          </Reveal>
          <Box sx={{display: "grid", gap: 2, mt: 5, gridTemplateColumns: {xs: "minmax(0,1fr)", sm: "repeat(2,minmax(0,1fr))", lg: "repeat(3,minmax(0,1fr))"}}}>
            {SECTIONS.map((s, i) => {
              const Icon = s.icon, color = C[s.id];
              return (
                <Reveal key={s.id} delay={i * 0.07} y={30}>
                  <Paper variant="outlined" component="a" href={`#${s.id}`} sx={{display: "block", p: 2.25, height: "100%", borderRadius: "20px", textDecoration: "none", color: "inherit", position: "relative", overflow: "hidden",
                    transition: "transform .45s cubic-bezier(.22,1,.36,1), border-color .3s, box-shadow .45s", "&:hover, &:focus-visible": {transform: "translateY(-5px)", borderColor: color, boxShadow: `0 18px 40px -22px ${color}`, outline: "none"}}}>
                    <Box sx={{width: 38, height: 38, borderRadius: 2.5, display: "grid", placeItems: "center", bgcolor: `${color}26`, color, mb: 1.5}}><Icon fontSize="small" /></Box>
                    <Typography variant="caption" color="text.secondary" sx={{fontFamily: "monospace", display: "block", overflowWrap: "anywhere"}}>{s.chip}</Typography>
                    <Typography variant="h6" sx={{mt: 0.25, fontSize: "1.15rem"}}>{s.current(v)}</Typography>
                    <Typography variant="caption" sx={{color, fontWeight: 700}}>What this means →</Typography>
                  </Paper>
                </Reveal>
              );
            })}
          </Box>
        </Box>

        <Box id="journey" sx={{scrollMarginTop: 90, pb: {xs: 5, md: 8}}}>
          <Reveal><Typography variant="h2" sx={{fontSize: {xs: "1.8rem", md: "2.6rem"}, maxWidth: 720, mb: 1}}>Follow one question through.</Typography>
            <Typography color="text.secondary" sx={{mb: 3, maxWidth: 640}}>Seven steps from the moment you press Ask. It plays by itself; click any step to take over.</Typography></Reveal>
          <Reveal><ErrorBoundary><Journey live={v} colors={C} /></ErrorBoundary></Reveal>
        </Box>

        <Box sx={{display: "grid", gap: {lg: 4}, gridTemplateColumns: {xs: "minmax(0,1fr)", lg: "170px minmax(0,1fr)"}, alignItems: "start"}}>
          <SectionNav sections={nav} label="On this page" />
          <Box sx={{minWidth: 0}}>
            {SECTIONS.map((s, k) => <ConceptSection key={s.id} s={s} v={v} health={health?.retrieval ? health : null} k={k} />)}
            <Box component="section" id="glossary" aria-labelledby="glossary-h" sx={{scrollMarginTop: 90, pt: {xs: 5, md: 9}, borderTop: 1, borderColor: "divider"}}>
              <Reveal>
                <Typography id="glossary-h" variant="h3" sx={{fontSize: {xs: "1.7rem", md: "2.3rem"}, mb: 1}}>Glossary</Typography>
                <Typography color="text.secondary" sx={{mb: 3}}>Every technical word used on this page, in one sentence.</Typography>
              </Reveal>
              {GLOSSARY.map(([term, def], i) => (
                <Reveal key={term} delay={Math.min(i, 5) * 0.04} y={14}>
                  <Accordion disableGutters elevation={0} variant="outlined" sx={{"&:not(:last-child)": {borderBottom: 0}, "&:before": {display: "none"}, ...(i === 0 && {borderTopLeftRadius: 16, borderTopRightRadius: 16}), ...(i === GLOSSARY.length - 1 && {borderBottomLeftRadius: 16, borderBottomRightRadius: 16}), bgcolor: "transparent"}}>
                    <AccordionSummary expandIcon={<ExpandMore />}><Typography sx={{fontWeight: 650}}>{term}</Typography></AccordionSummary>
                    <AccordionDetails><Typography variant="body2" color="text.secondary">{def}</Typography></AccordionDetails>
                  </Accordion>
                </Reveal>
              ))}
            </Box>
            <Reveal>
              <Paper variant="outlined" sx={{mt: 8, p: {xs: 3, md: 5}, borderRadius: "24px", textAlign: "center", background: (t) => `linear-gradient(135deg,${t.palette.primary.main}14,${t.palette.secondary.main}14)`}}>
                <Typography variant="h4" sx={{fontSize: {xs: "1.5rem", md: "2rem"}}}>See it for yourself</Typography>
                <Typography color="text.secondary" sx={{mt: 1, mb: 3}}>Ask a question, then open Routing and timing to see these settings at work on your own question.</Typography>
                <Button component={NextLink} href="/" variant="contained" size="large" endIcon={<ArrowForward />} sx={{borderRadius: 999, px: 4}}>Ask a question</Button>
              </Paper>
            </Reveal>
          </Box>
        </Box>
        <Box component="footer" sx={{mt: 6, pt: 3, borderTop: 1, borderColor: "divider"}}>
          <Typography variant="caption" color="text.secondary">Live values come from the running backend. Numbers on this page were measured on this machine with a local model and are not guarantees; where a set was small, it says so.</Typography>
        </Box>
      </Container>
    </>
  );
}
