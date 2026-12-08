"use client";
import {useEffect, useRef, useState} from "react";
import {AnimatePresence, motion} from "framer-motion";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Fab from "@mui/material/Fab";
import Fade from "@mui/material/Fade";
import Typography from "@mui/material/Typography";
import ArrowUp from "@mui/icons-material/KeyboardArrowUpRounded";
import Header, {useHealth} from "./components/Header";
import Hero from "./components/Hero";
import Composer from "./components/Composer";
import Working from "./components/Working";
import HistoryDrawer from "./components/HistoryDrawer";
import HowItWorks from "./components/HowItWorks";
import Dashboard from "./components/Dashboard";
import ErrorBoundary from "./components/ErrorBoundary";
import {AskResult, SearchResult} from "./components/ResultView";
import {EASE, ScrollProgress, ViewTransition} from "./components/motion";
import {useAsk} from "./hooks/useAsk";

export default function Page() {
  const [tab, setTab] = useState("ask");
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState("ask");
  const [compare, setCompare] = useState(null);  // null = automatic, true = always, false = never
  const [clouds, setClouds] = useState([]);  // [] = automatic: the router decides from the wording
  const [drawer, setDrawer] = useState(false);
  const [showTop, setShowTop] = useState(false);
  const health = useHealth();
  const {state, elapsed, run, cancel, history, pin, remove, clear} = useAsk();
  const heading = useRef(null);
  const resultRef = useRef(null);

  // Deep link from the other pages: /?tab=dashboard
  useEffect(() => { if (new URLSearchParams(window.location.search).get("tab") === "dashboard") setTab("dashboard"); }, []);
  useEffect(() => { const f = () => setShowTop(window.scrollY > 900); f(); window.addEventListener("scroll", f, {passive: true}); return () => window.removeEventListener("scroll", f); }, []);
  // On arrival of a result: scroll to it and move keyboard/screen-reader focus to its heading.
  useEffect(() => {
    if (state.phase === "done") { resultRef.current?.scrollIntoView({behavior: "smooth", block: "start"}); setTimeout(() => heading.current?.focus({preventScroll: true}), 400); }
  }, [state.phase, state.data]);

  const submit = (q, m = mode) => { setQuery(q); setMode(m); setTab("ask"); run(q, m, clouds, compare); };
  const running = state.phase === "running";
  return (
    <Box sx={{overflowX: "clip"}}>
      <ScrollProgress />
      <Header tab={tab} onTab={setTab} health={health} historyCount={history.length} onHistory={() => setDrawer(true)} />
      <Container maxWidth="lg" component="main" sx={{pb: 10}}>
        {health === null && <Alert severity="error" sx={{mt: 2}}>The backend is not reachable. Start it on port 8000 (see the README). The page will reconnect on its own.</Alert>}
        <AnimatePresence mode="wait" initial={false}><ViewTransition key={tab}>
        {tab === "dashboard" ? <ErrorBoundary><Dashboard /></ErrorBoundary> : <>
          <Hero />
          <Composer value={query} onChange={setQuery} mode={mode} onMode={setMode} onSubmit={submit} onCancel={cancel} running={running} clouds={clouds} onClouds={setClouds} docs={health?.docs} compare={compare} onCompare={setCompare} />
          <Box aria-live="polite" sx={{position: "absolute", width: "1px", height: "1px", overflow: "hidden", clip: "rect(0 0 0 0)"}}>{running ? "Working on your question." : state.phase === "done" ? "Answer ready." : state.phase === "error" ? state.error.message : ""}</Box>
          <AnimatePresence initial={false}>{running && (
            <motion.div key="working" initial={{opacity: 0, y: 14}} animate={{opacity: 1, y: 0}} exit={{opacity: 0, y: -8, transition: {duration: 0.2}}} transition={{duration: 0.4, ease: EASE}}>
              <Working elapsed={elapsed} mode={mode} />
            </motion.div>)}</AnimatePresence>
          {state.phase === "error" && (
            <Alert severity="error" sx={{mt: 4, borderRadius: 3}} action={state.error.kind !== "invalid" && <Button color="inherit" size="small" onClick={() => run(state.query, state.mode, state.providers, state.compare)}>Try again</Button>}>
              <Typography sx={{fontWeight: 700}}>{state.error.message}</Typography>
              {state.error.kind === "server" && <Typography variant="body2">The backend returned an error. Your question was not lost; it is still in the box above.</Typography>}
            </Alert>)}
          <Box ref={resultRef} sx={{scrollMarginTop: 80}}>
            <ErrorBoundary resetKey={state.data}>
              {state.phase === "done" && (state.mode === "ask"
                ? <AskResult data={state.data} trace={state.trace} onAsk={(q) => submit(q, "ask")} headingRef={heading} />
                : <SearchResult data={state.data} headingRef={heading} />)}
            </ErrorBoundary>
          </Box>
          <HowItWorks />
        </>}
        </ViewTransition></AnimatePresence>
        <Box component="footer" sx={{mt: 4, pt: 3, borderTop: 1, borderColor: "divider"}}>
          <Typography variant="caption" color="text.secondary">Answers cite only evidence the tools returned. Confidence is a heuristic, not a calibrated probability. History is stored in this browser only.</Typography>
        </Box>
      </Container>
      <HistoryDrawer open={drawer} onClose={() => setDrawer(false)} history={history} onRun={submit} onPin={pin} onRemove={remove} onClear={clear} />
      <Fade in={showTop}><Fab size="small" color="primary" aria-label="Back to top" onClick={() => window.scrollTo({top: 0, behavior: "smooth"})} sx={{position: "fixed", right: 24, bottom: 24}}><ArrowUp /></Fab></Fade>
    </Box>
  );
}
