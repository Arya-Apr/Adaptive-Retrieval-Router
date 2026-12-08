"use client";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import Psychology from "@mui/icons-material/PsychologyRounded";
import AltRoute from "@mui/icons-material/AltRouteRounded";
import Hub from "@mui/icons-material/HubRounded";
import Verified from "@mui/icons-material/VerifiedRounded";
import {Reveal} from "./motion";

const STEPS = [
  [Psychology, "1. Understand", "Typos repaired, filler stripped, intent and Azure services detected. Deterministic and instant.", "#8d99ff"],
  [AltRoute, "2. Route", "A fine-tuned gate scores the SDK, live-docs and synthesis experts and activates only what the question needs.", "#2dd4a8"],
  [Hub, "3. Retrieve", "Hybrid BM25 + vector search with reranking over the installed SDK, plus Microsoft Learn read live.", "#ffb454"],
  [Verified, "4. Verify and cite", "Every cited symbol is checked against the installed package. Citations come only from evidence tools returned.", "#ff8fa3"],
];

export default function HowItWorks() {
  return (
    <Box sx={{py: {xs: 8, md: 14}}}>
      <Reveal><Typography variant="h2" sx={{fontSize: {xs: "2rem", md: "3rem"}, maxWidth: 720}}>Four stages between your question and the answer.</Typography></Reveal>
      <Box sx={{display: "grid", gap: 3, mt: 6, gridTemplateColumns: {xs: "minmax(0,1fr)", sm: "repeat(2,minmax(0,1fr))", lg: "repeat(4,minmax(0,1fr))"}}}>
        {STEPS.map(([Icon, title, text, color], i) => (
          <Reveal key={title} delay={i * 0.1} y={40}>
            <Paper variant="outlined" sx={{p: 3, height: "100%", borderRadius: 4, transition: "transform .5s cubic-bezier(.22,1,.36,1), border-color .3s, box-shadow .5s", "&:hover": {transform: "translateY(-6px)", borderColor: color, boxShadow: `0 20px 40px -24px ${color}`}}}>
              <Box sx={{width: 46, height: 46, borderRadius: 3, display: "grid", placeItems: "center", mb: 2, bgcolor: `${color}22`, color}}><Icon /></Box>
              <Typography variant="h6" gutterBottom>{title}</Typography>
              <Typography variant="body2" color="text.secondary">{text}</Typography>
            </Paper>
          </Reveal>
        ))}
      </Box>
    </Box>
  );
}
