"use client";
import {useRef} from "react";
import NextLink from "next/link";
import {motion, useScroll, useSpring, useTransform} from "framer-motion";
import {useReduce} from "./motion";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import Stack from "@mui/material/Stack";
import Chip from "@mui/material/Chip";

const ORBS = [["#6f7cff", "-4%", "-10%", 380, -120], ["#2dd4a8", "62%", "-6%", 320, 160], ["#ffb454", "30%", "55%", 260, -80]];

export default function Hero() {
  const ref = useRef(null);
  const reduce = useReduce();
  const {scrollYProgress: raw} = useScroll({target: ref, offset: ["start start", "end start"]});
  // Spring-smoothed so wheel notches glide instead of stepping.
  const scrollYProgress = useSpring(raw, {stiffness: 90, damping: 26, mass: 0.4, restDelta: 0.0005});
  const textY = useTransform(scrollYProgress, [0, 1], [0, 90]);
  const fade = useTransform(scrollYProgress, [0, 0.8], [1, 0]);
  return (
    <Box ref={ref} sx={{position: "relative", pt: {xs: 7, md: 12}, pb: {xs: 5, md: 8}}}>
      {ORBS.map(([c, left, top, size, travel], i) => <Orb key={i} color={c} left={left} top={top} size={size} travel={travel} progress={scrollYProgress} reduce={reduce} />)}
      <Box component={motion.div} style={reduce ? undefined : {y: textY, opacity: fade}} sx={{position: "relative", maxWidth: 860, willChange: "transform, opacity"}}>
        <Stack direction="row" spacing={1} sx={{mb: 3, flexWrap: "wrap", rowGap: 1}}>
          {[["Mixture of experts", "gate"], ["Hybrid retrieval", "retrieval"], ["Verified citations", "journey"]].map(([l, to]) => <Chip key={l} component={NextLink} href={`/system#${to}`} clickable size="small" variant="outlined" label={l} />)}
        </Stack>
        <Typography variant="h1" sx={{fontSize: {xs: "2.6rem", md: "4.6rem"}}}>
          Ask about any cloud.<br />
          <Box component="span" sx={{background: "linear-gradient(90deg,#8d99ff,#2dd4a8 60%,#ffb454)", WebkitBackgroundClip: "text", backgroundClip: "text", color: "transparent"}}>Watch it think.</Box>
        </Typography>
        <Typography color="text.secondary" sx={{mt: 3, fontSize: {xs: "1.05rem", md: "1.25rem"}, maxWidth: 680}}>
          Azure, AWS or Google Cloud: your question is understood, a smart router picks which cloud's official documentation to read, expert agents
          answer from it with sources, and every stage is inspectable.
        </Typography>
      </Box>
    </Box>
  );
}

function Orb({color, left, top, size, travel, progress, reduce}) {
  const y = useTransform(progress, [0, 1], [0, travel]);
  // A radial gradient fades out on its own; a CSS blur() filter on a moving layer forces an expensive repaint every scroll frame.
  return <Box component={motion.div} style={reduce ? undefined : {y}} aria-hidden="true"
    sx={{position: "absolute", left, top, width: size * 1.6, height: size * 1.6, borderRadius: "50%", pointerEvents: "none", willChange: "transform",
      background: `radial-gradient(closest-side, ${color}30, ${color}12 55%, transparent 100%)`}} />;
}
