"use client";
import NextLink from "next/link";
import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Tooltip from "@mui/material/Tooltip";

const STATES = {
  connecting: {label: "Connecting", color: "warning.main", hint: "Reaching the backend…"},
  online: {label: "Online", color: "secondary.main", hint: "Backend connected. Click to see what is running and how it is used."},
  offline: {label: "Offline", color: "error.main", hint: "The backend is not reachable. Click for what that means and how to start it."},
};

/** One quiet status indicator instead of a row of jargon chips. The detail lives on the System page it links to. */
export default function StatusPill({health}) {
  const key = health === undefined ? "connecting" : health === null ? "offline" : "online";
  const s = STATES[key];
  return (
    <Tooltip title={s.hint}>
      <ButtonBase component={NextLink} href="/system#status" aria-label={`System status: ${s.label}. Open the System page.`}
        sx={{display: "inline-flex", alignItems: "center", gap: 1, px: {xs: 1.1, md: 1.5}, py: 0.6, borderRadius: 999, border: 1, borderColor: "divider", fontSize: 13, fontWeight: 650, color: "text.secondary",
          transition: "border-color .25s, background-color .25s", "&:hover": {borderColor: s.color, bgcolor: "action.hover"}}}>
        <Box sx={{position: "relative", width: 9, height: 9, flexShrink: 0}} aria-hidden="true">
          <Box sx={{position: "absolute", inset: 0, borderRadius: "50%", bgcolor: s.color}} />
          {key === "online" && <Box sx={{position: "absolute", inset: 0, borderRadius: "50%", bgcolor: s.color, animation: "atlasPing 2.4s cubic-bezier(0,0,.2,1) infinite",
            "@keyframes atlasPing": {"0%": {transform: "scale(1)", opacity: 0.55}, "80%, 100%": {transform: "scale(2.6)", opacity: 0}}}} />}
        </Box>
        <Box component="span" sx={{display: {xs: "none", sm: "inline"}}}>{s.label}</Box>
      </ButtonBase>
    </Tooltip>
  );
}
