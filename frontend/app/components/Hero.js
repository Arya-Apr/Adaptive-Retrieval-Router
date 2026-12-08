"use client";
import {useRef} from "react";
import {motion, useReducedMotion, useScroll, useTransform} from "framer-motion";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import Stack from "@mui/material/Stack";
import Chip from "@mui/material/Chip";

const ORBS = [["#6f7cff", "8%", "-6%", 380, -120], ["#2dd4a8", "70%", "10%", 320, 160], ["#ffb454", "40%", "60%", 260, -80]];

export default function Hero() {
  const ref = useRef(null);
  const reduce = useReducedMotion();
  const {scrollYProgress} = useScroll({target: ref, offset: ["start start", "end start"]});
  const textY = useTransform(scrollYProgress, [0, 1], [0, reduce ? 0 : 90]);
  const fade = useTransform(scrollYProgress, [0, 0.8], [1, reduce ? 1 : 0]);
  return (
    <Box ref={ref} sx={{position: "relative", overflow: "hidden", pt: {xs: 7, md: 12}, pb: {xs: 5, md: 8}}}>
      {ORBS.map(([c, left, top, size, travel], i) => <Orb key={i} color={c} left={left} top={top} size={size} travel={travel} progress={scrollYProgress} reduce={reduce} />)}
      <Box component={motion.div} style={{y: textY, opacity: fade}} sx={{position: "relative", maxWidth: 860}}>
        <Stack direction="row" spacing={1} sx={{mb: 3, flexWrap: "wrap", rowGap: 1}}>
          {["Mixture of experts", "Hybrid retrieval", "Verified citations"].map((l) => <Chip key={l} size="small" variant="outlined" label={l} />)}
        </Stack>
        <Typography variant="h1" sx={{fontSize: {xs: "2.6rem", md: "4.6rem"}}}>
          Ask about Azure.<br />
          <Box component="span" sx={{background: "linear-gradient(90deg,#8d99ff,#2dd4a8 60%,#ffb454)", WebkitBackgroundClip: "text", backgroundClip: "text", color: "transparent"}}>Watch it think.</Box>
        </Typography>
        <Typography color="text.secondary" sx={{mt: 3, fontSize: {xs: "1.05rem", md: "1.25rem"}, maxWidth: 680}}>
          Your question is understood, routed to expert agents over the Azure SDK installed here and live Microsoft Learn, verified, and answered with sources.
          Every stage is inspectable.
        </Typography>
      </Box>
    </Box>
  );
}

function Orb({color, left, top, size, travel, progress, reduce}) {
  const y = useTransform(progress, [0, 1], [0, reduce ? 0 : travel]);
  return <Box component={motion.div} style={{y}} aria-hidden="true" sx={{position: "absolute", left, top, width: size, height: size, borderRadius: "50%", background: color, opacity: 0.16, filter: "blur(90px)", pointerEvents: "none"}} />;
}
