"use client";
import {useEffect, useState} from "react";
import AppBar from "@mui/material/AppBar";
import Toolbar from "@mui/material/Toolbar";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import Badge from "@mui/material/Badge";
import DarkMode from "@mui/icons-material/DarkModeOutlined";
import LightMode from "@mui/icons-material/LightModeOutlined";
import History from "@mui/icons-material/HistoryRounded";
import NextLink from "next/link";
import StatusPill from "./StatusPill";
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
  return (
    <AppBar position="sticky" color="transparent" elevation={0} sx={{backdropFilter: "blur(18px)", bgcolor: (t) => (t.palette.mode === "dark" ? "rgba(10,13,20,.72)" : "rgba(244,245,251,.8)"), borderBottom: 1, borderColor: "divider"}}>
      <Toolbar sx={{gap: {xs: 0.75, md: 2}, flexWrap: "nowrap", minHeight: {xs: 56, md: 64}, px: {xs: 1.5, md: 3}}}>
        <Box sx={{display: "flex", alignItems: "center", gap: 1.2, mr: {xs: 0, md: 1}, flexShrink: 0}}>
          <Box sx={{width: 34, height: 34, borderRadius: 2.2, display: "grid", placeItems: "center", color: "#fff", fontWeight: 800,
            background: "linear-gradient(135deg,#6f7cff,#2dd4a8)"}} aria-hidden="true">A</Box>
          <Typography sx={{letterSpacing: "-0.02em", fontWeight: 800, display: {xs: "none", sm: "block"}}}>Atlas</Typography>
        </Box>
        {/* Real links, so each section is a URL (open in a new tab, bookmark). On the home page Ask/Dashboard switch in place. */}
        <Tabs value={tab} onChange={(_, v) => onTab?.(v)} aria-label="Sections" variant="scrollable" scrollButtons={false} sx={{minHeight: 40, minWidth: 0, flexShrink: 1, "& .MuiTab-root": {minHeight: 40, minWidth: {xs: 64, md: 90}, px: {xs: 1.25, md: 2}}}}>
          {[["ask", "Ask", "/"], ["dashboard", "Dashboard", "/?tab=dashboard"], ["system", "How it works", "/system"]].map(([v, label, href]) => (
            <Tab key={v} value={v} label={v === "system" ? <><Box component="span" sx={{display: {xs: "none", sm: "inline"}}}>How it works</Box><Box component="span" sx={{display: {xs: "inline", sm: "none"}}}>Guide</Box></> : label} component={NextLink} href={href}
              onClick={(e) => { if (onTab && v !== "system" && !(e.metaKey || e.ctrlKey || e.shiftKey)) e.preventDefault(); }} />
          ))}
        </Tabs>
        <Box sx={{flex: 1, minWidth: 0}} />
        <StatusPill health={health} />
        {onHistory && <Tooltip title="History"><IconButton onClick={onHistory} aria-label="Open history"><Badge badgeContent={historyCount} color="primary" max={99}><History /></Badge></IconButton></Tooltip>}
        <Tooltip title={mode === "dark" ? "Light mode" : "Dark mode"}><IconButton onClick={toggle} aria-label="Toggle colour mode">{mode === "dark" ? <LightMode /> : <DarkMode />}</IconButton></Tooltip>
      </Toolbar>
    </AppBar>
  );
}
