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
import {Segmented} from "./motion";

export const EXAMPLES = [
  ["Where do I start?", "I want to learn about Azure AI, which document should I refer first?"],
  ["SDK how-to", "How do I upload a blob with the Python SDK?"],
  ["Troubleshoot", "Why does upload_blob raise ResourceExistsError?"],
  ["Compare", "Compare the Python SDK's credential classes with current Azure authentication guidance"],
  ["Latest", "What are the latest Azure storage redundancy options?"],
];
const MAX = 2000;

function Key({children}) {
  return <Box component="kbd" sx={{font: "inherit", fontSize: 11.5, fontWeight: 600, px: 0.7, py: 0.1, borderRadius: 1, border: 1, borderColor: "divider", bgcolor: "action.hover", color: "text.secondary"}}>{children}</Box>;
}

/**
 * The question box: one surface (mode switch, text, shortcuts, examples, send), no floating label and no nested outline.
 * The whole surface lights up while the text has focus. Enter sends, Shift+Enter inserts a new line.
 */
export default function Composer({value, onChange, mode, onMode, onSubmit, onCancel, running}) {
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
        placeholder={mode === "ask" ? "Ask anything about the Azure SDK or Azure services…" : "Search the indexed Azure SDK reference…"}
        slotProps={{input: {"aria-label": "Your question", maxLength: MAX, onKeyDown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}}}
        sx={{px: {xs: 2, md: 2.75}, pt: 1.5, pb: 1.25, fontSize: {xs: 16, md: 18}, lineHeight: 1.6, alignItems: "flex-start", color: "text.primary",
          "& textarea": {resize: "none", caretColor: (t) => t.palette.primary.main}, "& textarea::placeholder": {color: "text.secondary", opacity: 0.7}}} />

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
