"use client";
import {useEffect, useState} from "react";
import AppBar from "@mui/material/AppBar";
import Toolbar from "@mui/material/Toolbar";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import Badge from "@mui/material/Badge";
import DarkMode from "@mui/icons-material/DarkModeOutlined";
import LightMode from "@mui/icons-material/LightModeOutlined";
import History from "@mui/icons-material/HistoryRounded";
import {useColorMode} from "../providers";
import {api} from "../lib/api";

export function useHealth() {
  const [health, setHealth] = useState(undefined); // undefined = loading, null = down
  useEffect(() => {
    let alive = true;
    const poll = () => api.health().then((h) => alive && setHealth(h)).catch(() => alive && setHealth(null));
    poll();
    const t = setInterval(poll, 15000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  return health;
}

export default function Header({tab, onTab, health, historyCount, onHistory}) {
  const {mode, toggle} = useColorMode();
  const r = health?.retrieval;
  const strategy = r?.dense_ready === false ? "bm25 only" : r?.strategy?.replace("_", " + ");
  return (
    <AppBar position="sticky" color="transparent" elevation={0} sx={{backdropFilter: "blur(18px)", bgcolor: (t) => (t.palette.mode === "dark" ? "rgba(10,13,20,.72)" : "rgba(244,245,251,.8)"), borderBottom: 1, borderColor: "divider"}}>
      <Toolbar sx={{gap: 2, flexWrap: "wrap", minHeight: {xs: 56, md: 64}}}>
        <Box sx={{display: "flex", alignItems: "center", gap: 1.2, mr: 1}}>
          <Box sx={{width: 34, height: 34, borderRadius: 2.2, display: "grid", placeItems: "center", color: "#fff", fontWeight: 800,
            background: "linear-gradient(135deg,#6f7cff,#2dd4a8)"}} aria-hidden="true">A</Box>
          <Typography sx={{letterSpacing: "-0.02em", fontWeight: 800}}>Atlas</Typography>
        </Box>
        <Tabs value={tab} onChange={(_, v) => onTab(v)} aria-label="Sections" sx={{minHeight: 40, "& .MuiTab-root": {minHeight: 40}}}>
          <Tab value="ask" label="Ask" /><Tab value="dashboard" label="Dashboard" />
        </Tabs>
        <Box sx={{flex: 1}} />
        <Box sx={{display: {xs: "none", md: "flex"}, gap: 0.8}} aria-label="Backend status" role="group">
          {health === undefined && <Chip size="small" label="connecting…" />}
          {health === null && <Chip size="small" color="error" label="backend offline" />}
          {health && <>
            <Chip size="small" color="secondary" variant="outlined" label="online" />
            <Tooltip title="How candidates are found"><Chip size="small" variant="outlined" label={`retrieval: ${strategy}`} /></Tooltip>
            <Tooltip title="Which model scores the experts"><Chip size="small" variant="outlined" label={`gate: ${health.agents?.gate}`} /></Tooltip>
            <Tooltip title={health.cache?.fast_path ? "One model call per expert" : "Multi-call tool loops"}><Chip size="small" variant="outlined" label={health.cache?.fast_path ? "fast path" : "tool loops"} /></Tooltip>
            <Tooltip title={health.cache?.redis ? "In-process L1 plus shared Redis" : "In-process cache only"}><Chip size="small" variant="outlined" label={health.cache?.redis ? "cache: L1+Redis" : "cache: L1"} /></Tooltip>
          </>}
        </Box>
        <Tooltip title="History"><IconButton onClick={onHistory} aria-label="Open history"><Badge badgeContent={historyCount} color="primary" max={99}><History /></Badge></IconButton></Tooltip>
        <Tooltip title={mode === "dark" ? "Light mode" : "Dark mode"}><IconButton onClick={toggle} aria-label="Toggle colour mode">{mode === "dark" ? <LightMode /> : <DarkMode />}</IconButton></Tooltip>
      </Toolbar>
    </AppBar>
  );
}
