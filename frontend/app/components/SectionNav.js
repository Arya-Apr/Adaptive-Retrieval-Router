"use client";
import {useEffect, useState} from "react";
import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Typography from "@mui/material/Typography";

/** Sticky scroll-spy: highlights the section in view and scrolls to one on click. */
export default function SectionNav({sections, label = "Result sections"}) {
  const [active, setActive] = useState(sections[0]?.id);
  useEffect(() => {
    const els = sections.map((s) => document.getElementById(s.id)).filter(Boolean);
    const io = new IntersectionObserver((entries) => {
      const vis = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
      if (vis) setActive(vis.target.id);
    }, {rootMargin: "-20% 0px -65% 0px"});
    els.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, [sections]);
  return (
    <Box component="nav" aria-label={label} sx={{position: "sticky", top: 88, minWidth: 0, display: {xs: "none", lg: "block"}, alignSelf: "start"}}>
      <Typography variant="overline" color="text.secondary">On this page</Typography>
      {sections.map((s) => (
        <ButtonBase key={s.id} onClick={() => document.getElementById(s.id)?.scrollIntoView({behavior: "smooth", block: "start"})} aria-current={active === s.id ? "location" : undefined}
          sx={{display: "block", width: "100%", textAlign: "left", py: 0.8, pl: 1.8, borderLeft: 2, borderColor: active === s.id ? "primary.main" : "divider", color: active === s.id ? "primary.main" : "text.secondary",
            fontWeight: active === s.id ? 700 : 500, transition: "all .2s", "&:hover": {color: "text.primary", pl: 2.4}}}>
          {s.label}
        </ButtonBase>
      ))}
    </Box>
  );
}
