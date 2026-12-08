"use client";
import {useEffect, useRef, useState} from "react";
import {animate, motion, useInView, useMotionValue, useReducedMotion, useScroll, useSpring, useTransform} from "framer-motion";

/**
 * prefers-reduced-motion, safe for server rendering. framer's own hook already answers `true` on the first client render while the server
 * rendered for `false`, which breaks hydration. This one reports `false` until the page has mounted; components therefore always render the
 * same initial markup and only shorten their transitions to zero once it flips.
 */
export function useReduce() {
  const r = useReducedMotion();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  return mounted && !!r;
}
import Box from "@mui/material/Box";

/** One easing curve for the whole app (an "ease-out-quint": quick start, long soft landing). */
export const EASE = [0.22, 1, 0.36, 1];

/** Fade-and-rise as it scrolls into view. Starts slightly before the element is fully visible so it never pops. Respects reduced motion. */
export function Reveal({children, delay = 0, y = 24, once = true, amount = 0.15, sx, ...rest}) {
  const reduce = useReduce();
  return (
    <motion.div initial={{opacity: 0, y}} whileInView={{opacity: 1, y: 0}} viewport={{once, amount, margin: "0px 0px -6% 0px"}}
      transition={{duration: reduce ? 0 : 0.75, delay: reduce ? 0 : delay, ease: EASE}} style={sx} {...rest}>
      {children}
    </motion.div>
  );
}

/** Cross-fade for swapping whole views (tabs). Pair with AnimatePresence mode="wait" and a `key`. */
export function ViewTransition({children}) {
  const reduce = useReduce();
  return (
    <motion.div initial={{opacity: 0, y: 10}} animate={{opacity: 1, y: 0}} exit={reduce ? {opacity: 0} : {opacity: 0, y: -6}}
      transition={{duration: reduce ? 0 : 0.28, ease: EASE}}>
      {children}
    </motion.div>
  );
}

export function ScrollProgress() {
  const {scrollYProgress} = useScroll();
  const scaleX = useSpring(scrollYProgress, {stiffness: 140, damping: 30, mass: 0.25, restDelta: 0.0005});
  return <Box component={motion.div} style={{scaleX}} sx={{position: "fixed", top: 0, left: 0, right: 0, height: 3, zIndex: 2000, transformOrigin: "0 50%", willChange: "transform",
    background: "linear-gradient(90deg,#6f7cff,#2dd4a8,#ffb454)"}} aria-hidden="true" />;
}

/** Number that counts up from its previous value to the new one. */
export function CountUp({value, duration = 1, suffix = "", decimals = 0}) {
  const reduce = useReduce();
  const mv = useMotionValue(0);
  const text = useTransform(mv, (v) => `${v.toFixed(decimals)}${suffix}`);
  useEffect(() => {
    const n = Number(value) || 0;
    if (reduce) { mv.set(n); return undefined; }
    const c = animate(mv, n, {duration, ease: EASE});
    return () => c.stop();
  }, [value, duration, reduce, mv]);
  return <motion.span>{text}</motion.span>;
}

/** Runs `render(inView)` once the element scrolls into view, for visuals that should start playing only when seen. */
export function InView({children, amount = 0.35, sx}) {
  const ref = useRef(null);
  const seen = useInView(ref, {once: true, amount});
  return <Box ref={ref} sx={sx}>{children(seen)}</Box>;
}

/**
 * Pill-shaped segmented control whose highlight slides between options (shared-layout animation).
 * `options` = [[value, label], ...]. Rendered as a radio group so it is one tab stop with arrow-key movement.
 */
export function Segmented({value, onChange, options, label, id = "seg", size = "md"}) {
  const reduce = useReduce();
  const move = (e, i) => {
    const d = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    const next = options[(i + d + options.length) % options.length][0];
    onChange(next);
    requestAnimationFrame(() => document.getElementById(`${id}-${next}`)?.focus());
  };
  return (
    <Box role="radiogroup" aria-label={label} sx={{display: "inline-flex", p: "3px", gap: "2px", borderRadius: 999, bgcolor: "action.hover", border: 1, borderColor: "divider", maxWidth: "100%", overflowX: "auto", scrollbarWidth: "none", "&::-webkit-scrollbar": {display: "none"}}}>
      {options.map(([v, text], i) => {
        const on = v === value;
        return (
          <Box key={v} id={`${id}-${v}`} component="button" type="button" role="radio" aria-checked={on} tabIndex={on ? 0 : -1} onClick={() => onChange(v)} onKeyDown={(e) => move(e, i)}
            sx={{position: "relative", border: 0, bgcolor: "transparent", cursor: "pointer", borderRadius: 999, px: size === "sm" ? 1.4 : 2, py: size === "sm" ? 0.5 : 0.75, font: "inherit",
              fontSize: size === "sm" ? 13 : 14, fontWeight: 650, color: on ? "primary.main" : "text.secondary", transition: "color .25s", whiteSpace: "nowrap",
              "&:hover": {color: on ? "primary.main" : "text.primary"}, "&:focus-visible": {outline: "2px solid", outlineColor: "primary.main", outlineOffset: 1}}}>
            {on && <Box component={motion.span} layoutId={`${id}-pill`} transition={reduce ? {duration: 0} : {type: "spring", stiffness: 420, damping: 36}}
              sx={{position: "absolute", inset: 0, borderRadius: 999, bgcolor: "background.paper", boxShadow: (t) => `0 1px 3px ${t.palette.mode === "dark" ? "rgba(0,0,0,.5)" : "rgba(18,22,43,.18)"}`, border: 1, borderColor: "divider"}} aria-hidden="true" />}
            <Box component="span" sx={{position: "relative"}}>{text}</Box>
          </Box>
        );
      })}
    </Box>
  );
}
