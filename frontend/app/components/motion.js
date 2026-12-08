"use client";
import {motion, useReducedMotion, useScroll, useSpring} from "framer-motion";
import Box from "@mui/material/Box";

/** Fade-and-rise as it scrolls into view. Respects prefers-reduced-motion. `delay` staggers siblings. */
export function Reveal({children, delay = 0, y = 28, once = true, amount = 0.2, sx, ...rest}) {
  const reduce = useReducedMotion();
  return (
    <motion.div initial={reduce ? false : {opacity: 0, y}} whileInView={{opacity: 1, y: 0}} viewport={{once, amount}}
      transition={{duration: 0.6, delay, ease: [0.2, 0.7, 0.2, 1]}} style={sx} {...rest}>
      {children}
    </motion.div>
  );
}

export function ScrollProgress() {
  const {scrollYProgress} = useScroll();
  const scaleX = useSpring(scrollYProgress, {stiffness: 120, damping: 24, mass: 0.2});
  return <Box component={motion.div} style={{scaleX}} sx={{position: "fixed", top: 0, left: 0, right: 0, height: 3, zIndex: 2000, transformOrigin: "0 50%",
    background: "linear-gradient(90deg,#6f7cff,#2dd4a8,#ffb454)"}} aria-hidden="true" />;
}

/** Number that counts up to its value (used for confidence and KPI tiles). */
export function CountUp({value, duration = 0.9, suffix = "", decimals = 0}) {
  const reduce = useReducedMotion();
  return (
    <motion.span key={value} initial={reduce ? false : {opacity: 0.2}} animate={{opacity: 1}} transition={{duration}}>
      {Number(value).toFixed(decimals)}{suffix}
    </motion.span>
  );
}
