"use client";
import {useEffect, useRef} from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Divider from "@mui/material/Divider";
import InputBase from "@mui/material/InputBase";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import Send from "@mui/icons-material/ArrowUpwardRounded";
import Stop from "@mui/icons-material/StopRounded";
import Tooltip from "@mui/material/Tooltip";
import {Segmented} from "./motion";
import {PROVIDERS} from "../lib/format";

export const EXAMPLES = [
  ["Where do I start?", "I want to learn about Azure AI, which document should I refer first?"],
  ["AWS how-to", "How do I enable versioning on an S3 bucket?"],
  ["Google Cloud", "How do I partition a BigQuery table?"],
  ["Compare clouds", "Compare Amazon S3 with Azure Blob Storage"],
  ["Equivalent", "What is the AWS equivalent of Azure Key Vault?"],
  ["Troubleshoot", "Why does upload_blob raise ResourceExistsError?"],
  ["Latest", "What's new in Amazon Bedrock?"],
];
const MAX = 2000;

function Key({children}) {
  return <Box component="kbd" sx={{font: "inherit", fontSize: 11.5, fontWeight: 600, px: 0.7, py: 0.1, borderRadius: 1, border: 1, borderColor: "divider", bgcolor: "action.hover", color: "text.secondary"}}>{children}</Box>;
}

/** "Auto" lets the smart router decide from the wording; picking clouds overrides it. A cloud whose docs are not set up is still selectable (the answer explains why). */
function CloudPicker({clouds, onChange, docs, disabled, compare, onCompare}) {
  const status = Object.fromEntries((docs || []).map((d) => [d.id, d]));
  const toggle = (id) => onChange(clouds.includes(id) ? clouds.filter((c) => c !== id) : [...clouds, id]);
  return (
    <Box role="group" aria-label="Which clouds to search" sx={{display: "flex", alignItems: "center", gap: 0.9, px: {xs: 1.5, md: 2.25}, pb: 1.25, overflowX: "auto", scrollbarWidth: "none", "&::-webkit-scrollbar": {display: "none"}}}>
      <Typography variant="caption" color="text.secondary" sx={{flexShrink: 0, mr: 0.3}}>Search in</Typography>
      <Chip size="small" label="Auto" clickable disabled={disabled} color={clouds.length === 0 ? "primary" : "default"} variant={clouds.length === 0 ? "filled" : "outlined"}
        onClick={() => onChange([])} aria-pressed={clouds.length === 0} sx={{flexShrink: 0, height: 28}} />
      {Object.entries(PROVIDERS).map(([id, p]) => {
        const on = clouds.includes(id), s = status[id], off = s && !s.available;
        return (
          <Tooltip key={id} title={off ? (s.note || "Documentation for this cloud is not available right now") : `Read only ${p.docs}`}>
            <Chip size="small" label={p.label + (off ? " ⚠" : "")} clickable disabled={disabled} onClick={() => toggle(id)} aria-pressed={on} variant={on ? "filled" : "outlined"}
              sx={{flexShrink: 0, height: 28, borderColor: on ? p.color : undefined, bgcolor: on ? p.color + "33" : undefined, color: "text.primary", fontWeight: on ? 700 : 500}} />
          </Tooltip>
        );
      })}
      <Typography variant="caption" color="text.secondary" sx={{flexShrink: 0, ml: 0.5}}>{clouds.length === 0 ? "the router decides from your wording" : "your choice overrides the router"}</Typography>
      {onCompare && <>
        <Box sx={{flex: 1, minWidth: 8}} />
        <Typography variant="caption" color="text.secondary" sx={{flexShrink: 0}} id="compare-label">Show the other clouds</Typography>
        <Tooltip title="After the answer, cards show how the same job is done on the other clouds. It runs alongside the answer and adds model calls.">
          <Box sx={{flexShrink: 0}}><Segmented id="compare" label="Show how other clouds do it" size="sm" value={compare === null ? "auto" : compare ? "on" : "off"}
            onChange={(v) => onCompare(v === "auto" ? null : v === "on")} options={[["auto", "Auto"], ["on", "Always"], ["off", "Never"]]} /></Box>
        </Tooltip>
      </>}
    </Box>
  );
}

/**
 * The question box: one surface (mode switch, text, shortcuts, examples, send), no floating label and no nested outline.
 * The whole surface lights up while the text has focus. Enter sends, Shift+Enter inserts a new line.
 */
export default function Composer({value, onChange, mode, onMode, onSubmit, onCancel, running, clouds = [], onClouds, docs, compare = null, onCompare}) {
  const ref = useRef(null);
  const ok = value.trim().length >= 2;
  const send = () => { if (ok && !running) onSubmit(value, mode); };

  useEffect(() => {
    const onKey = (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); ref.current?.focus(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  // Focus on load only where there is a physical keyboard: on phones it would pop the keyboard over the page.
  useEffect(() => { if (window.matchMedia?.("(pointer: fine)").matches) ref.current?.focus({preventScroll: true}); }, []);

  const near = value.length > MAX * 0.9;
  return (
    <Paper variant="outlined" component="form" onSubmit={(e) => { e.preventDefault(); send(); }}
      sx={{borderRadius: "22px", overflow: "hidden", transition: "border-color .3s, box-shadow .4s cubic-bezier(.22,1,.36,1)",
        boxShadow: (t) => (t.palette.mode === "dark" ? "0 18px 60px -28px rgba(111,124,255,.4)" : "0 18px 56px -28px rgba(67,82,217,.32)"),
        "&:focus-within": {borderColor: "primary.main", boxShadow: (t) => `0 0 0 4px ${t.palette.primary.main}26, 0 22px 64px -26px ${t.palette.primary.main}88`}}}>
      <Box sx={{display: "flex", alignItems: "center", gap: 2, px: {xs: 1.5, md: 2.25}, pt: {xs: 1.5, md: 2}}}>
        <Segmented id="mode" label="Mode" value={mode} onChange={onMode} options={[["ask", "Ask the experts"], ["search", "Classic search"]]} size="sm" />
        <Box sx={{flex: 1}} />
        <Box sx={{display: {xs: "none", md: "flex"}, alignItems: "center", gap: 0.7, color: "text.secondary", fontSize: 12.5}} aria-hidden="true">
          <Key>Enter</Key> send <Box component="span" sx={{opacity: 0.5, mx: 0.3}}>·</Box> <Key>Shift</Key>+<Key>Enter</Key> new line <Box component="span" sx={{opacity: 0.5, mx: 0.3}}>·</Box> <Key>Ctrl</Key>+<Key>K</Key> focus
        </Box>
      </Box>

      <InputBase multiline fullWidth minRows={2} maxRows={9} inputRef={ref} value={value} onChange={(e) => onChange(e.target.value)}
        placeholder={mode === "ask" ? "Ask about Azure, AWS or Google Cloud…" : "Search the indexed Azure SDK reference, plus the docs of any cloud you name…"}
        slotProps={{input: {"aria-label": "Your question", maxLength: MAX, onKeyDown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}}}
        sx={{px: {xs: 2, md: 2.75}, pt: 1.5, pb: 1.25, fontSize: {xs: 16, md: 18}, lineHeight: 1.6, alignItems: "flex-start", color: "text.primary",
          "& textarea": {resize: "none", caretColor: (t) => t.palette.primary.main}, "& textarea::placeholder": {color: "text.secondary", opacity: 0.7}}} />

      {mode === "ask" && onClouds && <CloudPicker clouds={clouds} onChange={onClouds} docs={docs} disabled={running} compare={compare} onCompare={onCompare} />}
      <Divider />
      <Box sx={{display: "flex", flexDirection: {xs: "column", md: "row"}, alignItems: {xs: "stretch", md: "center"}, gap: {xs: 1.25, md: 2}, px: {xs: 1.5, md: 2.25}, py: 1.5}}>
        <Box role="group" aria-label="Example questions"
          sx={{display: "flex", gap: 0.9, alignItems: "center", flex: 1, minWidth: 0, overflowX: "auto", py: 0.4, scrollbarWidth: "none", "&::-webkit-scrollbar": {display: "none"},
            maskImage: "linear-gradient(90deg,#000 calc(100% - 28px),transparent)", pr: 3}}>
          <Typography variant="caption" color="text.secondary" sx={{flexShrink: 0, mr: 0.3}}>Try</Typography>
          {EXAMPLES.map(([label, text]) => (
            <Chip key={label} size="small" label={label} variant="outlined" clickable disabled={running} onClick={() => { onChange(text); onSubmit(text, mode); }}
              sx={{flexShrink: 0, height: 28, transition: "background-color .2s, border-color .2s, transform .25s cubic-bezier(.22,1,.36,1)", "&:hover": {borderColor: "primary.main", transform: "translateY(-1px)"}}} />
          ))}
        </Box>
        <Box sx={{display: "flex", alignItems: "center", justifyContent: "space-between", gap: 1.5, flexShrink: 0}}>
          <Typography variant="caption" sx={{minWidth: 62, textAlign: "right", fontVariantNumeric: "tabular-nums", color: near ? "warning.main" : "text.secondary", opacity: value ? 1 : 0, transition: "opacity .25s"}}>{value.length}/{MAX}</Typography>
          {running
            ? <Button color="inherit" variant="outlined" startIcon={<Stop />} onClick={onCancel} sx={{borderRadius: 999, px: 2.5, minWidth: 112}}>Cancel</Button>
            : <Button type="submit" variant="contained" disabled={!ok} endIcon={<Send />} sx={{borderRadius: 999, px: 3, minWidth: 112, transition: "transform .25s cubic-bezier(.22,1,.36,1), box-shadow .25s", "&:not(.Mui-disabled):hover": {transform: "translateY(-1px)"}}}>{mode === "ask" ? "Ask" : "Search"}</Button>}
        </Box>
      </Box>
    </Paper>
  );
}
