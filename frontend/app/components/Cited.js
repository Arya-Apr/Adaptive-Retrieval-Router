"use client";
import {Fragment} from "react";
import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import {SOURCES} from "../lib/format";

/** Text with [n] markers turned into interactive chips: hover previews the source, click jumps to it. Unknown markers stay plain text. */
export default function Cited({text, citations, onCite}) {
  const byId = new Map(citations.map((c) => [c.id, c]));
  return text.split(/(\[\d+\])/g).map((part, i) => {
    const m = part.match(/^\[(\d+)\]$/);
    const c = m && byId.get(+m[1]);
    if (!c) return <Fragment key={i}>{part}</Fragment>;
    return (
      <Tooltip key={i} placement="top" title={<Box sx={{maxWidth: 320}}>
        <Typography variant="subtitle2">{c.title}</Typography>
        <Typography variant="caption" sx={{display: "block", opacity: 0.8}}>{SOURCES[c.source] || c.source}{c.expert ? ` · ${c.expert} expert` : ""}</Typography>
        {c.snippet && <Typography variant="caption" sx={{display: "block", mt: 0.5}}>{c.snippet.slice(0, 220)}{c.snippet.length > 220 ? "…" : ""}</Typography>}
        <Typography variant="caption" sx={{display: "block", mt: 0.5, opacity: 0.7}}>Click to jump to the source</Typography></Box>}>
        <ButtonBase component="span" onClick={() => onCite?.(c.id)} aria-label={`Source ${c.id}: ${c.title}`}
          sx={{display: "inline-grid", placeItems: "center", minWidth: 22, height: 22, px: 0.6, mx: 0.3, borderRadius: 1.4, verticalAlign: "0.1em", fontSize: 12, fontWeight: 800,
            bgcolor: "action.selected", color: "primary.main", transition: "all .15s", "&:hover,&:focus-visible": {bgcolor: "primary.main", color: "primary.contrastText", transform: "translateY(-1px)"}}}>
          {c.id}
        </ButtonBase>
      </Tooltip>
    );
  });
}
