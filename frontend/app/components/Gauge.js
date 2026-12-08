"use client";
import {motion, useReducedMotion} from "framer-motion";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import {band, pct} from "../lib/format";

/** Animated radial confidence gauge; the label is text as well as colour. */
export default function Gauge({value, size = 120, label = "confidence"}) {
  const reduce = useReducedMotion();
  const b = band(value), r = size / 2 - 9, c = 2 * Math.PI * r;
  return (
    <Box sx={{position: "relative", width: size, height: size, flexShrink: 0}} role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct(value)} aria-label={`Overall ${label}`}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} style={{transform: "rotate(-90deg)"}}>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="currentColor" strokeOpacity={0.12} strokeWidth={9} />
        <motion.circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={b.color} strokeWidth={9} strokeLinecap="round" strokeDasharray={c}
          initial={{strokeDashoffset: reduce ? c * (1 - value) : c}} animate={{strokeDashoffset: c * (1 - value)}} transition={{duration: 1.1, ease: [0.2, 0.7, 0.2, 1]}} />
      </svg>
      <Box sx={{position: "absolute", inset: 0, display: "grid", placeItems: "center", textAlign: "center"}}>
        <Box><Typography variant="h5" sx={{lineHeight: 1, fontWeight: 800}}>{pct(value)}%</Typography>
          <Typography variant="caption" sx={{color: b.color, fontWeight: 700}}>{b.key === "high" ? "High" : b.key === "mid" ? "Moderate" : "Low"}</Typography></Box>
      </Box>
    </Box>
  );
}
