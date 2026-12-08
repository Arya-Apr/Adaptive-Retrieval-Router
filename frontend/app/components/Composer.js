"use client";
import {useEffect, useRef} from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";
import Send from "@mui/icons-material/ArrowUpwardRounded";
import Stop from "@mui/icons-material/StopRounded";

export const EXAMPLES = [
  ["Where do I start?", "I want to learn about Azure AI, which document should I refer first?"],
  ["SDK how-to", "How do I upload a blob with the Python SDK?"],
  ["Troubleshoot", "Why does upload_blob raise ResourceExistsError?"],
  ["Compare", "Compare the Python SDK's credential classes with current Azure authentication guidance"],
  ["Latest", "What are the latest Azure storage redundancy options?"],
];

export default function Composer({value, onChange, mode, onMode, onSubmit, onCancel, running}) {
  const ref = useRef(null);
  useEffect(() => {
    const onKey = (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); ref.current?.focus(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const ok = value.trim().length >= 2;
  return (
    <Paper variant="outlined" component="form" onSubmit={(e) => { e.preventDefault(); if (ok && !running) onSubmit(value, mode); }}
      sx={{p: {xs: 1.5, md: 2.5}, borderRadius: 4, boxShadow: (t) => (t.palette.mode === "dark" ? "0 24px 80px -30px rgba(111,124,255,.45)" : "0 24px 70px -30px rgba(67,82,217,.35)")}}>
      <Stack direction="row" alignItems="center" spacing={1.5} sx={{mb: 1.5, flexWrap: "wrap", rowGap: 1}}>
        <ToggleButtonGroup exclusive size="small" value={mode} onChange={(_, v) => v && onMode(v)} aria-label="Mode">
          <ToggleButton value="ask">Ask the experts</ToggleButton>
          <ToggleButton value="search">Classic search</ToggleButton>
        </ToggleButtonGroup>
        <Box sx={{flex: 1}} />
        <Typography variant="caption" color="text.secondary" sx={{display: {xs: "none", sm: "block"}}}>Ctrl K to focus · Ctrl Enter to send</Typography>
      </Stack>
      <TextField inputRef={ref} multiline minRows={2} maxRows={8} fullWidth autoFocus value={value} onChange={(e) => onChange(e.target.value)}
        placeholder="Ask anything about the Azure SDK or Azure services…" label="Your question" slotProps={{htmlInput: {maxLength: 2000}}}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && ok && !running) onSubmit(value, mode); }} />
      <Stack direction="row" alignItems="center" spacing={1} sx={{mt: 1.5, flexWrap: "wrap", rowGap: 1}}>
        {EXAMPLES.map(([label, text]) => <Chip key={label} label={label} variant="outlined" clickable disabled={running} onClick={() => { onChange(text); onSubmit(text, mode); }} />)}
        <Box sx={{flex: 1}} />
        <Typography variant="caption" color="text.secondary">{value.length}/2000</Typography>
        {running
          ? <Button color="inherit" variant="outlined" startIcon={<Stop />} onClick={onCancel}>Cancel</Button>
          : <Button type="submit" variant="contained" disabled={!ok} endIcon={<Send />} sx={{px: 3}}>{mode === "ask" ? "Ask" : "Search"}</Button>}
      </Stack>
    </Paper>
  );
}
