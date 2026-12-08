import {createTheme} from "@mui/material/styles";

export const EXPERT_COLORS = {sdk: "#6f7cff", live: "#2dd4a8", synthesis: "#ffb454"};

export function makeTheme(mode) {
  const dark = mode === "dark";
  return createTheme({
    palette: {
      mode,
      primary: {main: dark ? "#7c8cff" : "#4352d9"},
      secondary: {main: dark ? "#2dd4a8" : "#0a8f6e"},
      warning: {main: dark ? "#ffb454" : "#b86a00"},
      background: {default: dark ? "#0a0d14" : "#f4f5fb", paper: dark ? "#121726" : "#ffffff"},
      text: {primary: dark ? "#e8ebf7" : "#12162b", secondary: dark ? "#a3abc7" : "#4b5275"},
      divider: dark ? "rgba(255,255,255,.09)" : "rgba(18,22,43,.1)",
    },
    shape: {borderRadius: 16},
    typography: {
      fontFamily: '"Inter","Segoe UI Variable","Segoe UI",system-ui,sans-serif',
      h1: {fontWeight: 800, letterSpacing: "-0.035em", lineHeight: 1.04},
      h2: {fontWeight: 750, letterSpacing: "-0.025em"},
      h3: {fontWeight: 700, letterSpacing: "-0.015em"},
      h4: {fontWeight: 700}, h5: {fontWeight: 700}, h6: {fontWeight: 650},
      button: {textTransform: "none", fontWeight: 650},
    },
    components: {
      MuiCssBaseline: {styleOverrides: {html: {scrollBehavior: "smooth"}, body: {WebkitFontSmoothing: "antialiased"},
        "@media (prefers-reduced-motion: reduce)": {"*, *::before, *::after": {animationDuration: ".001ms !important", transitionDuration: ".001ms !important", scrollBehavior: "auto !important"}}}},
      MuiPaper: {styleOverrides: {root: {backgroundImage: "none"}}},
      MuiButton: {defaultProps: {disableElevation: true}},
      MuiChip: {styleOverrides: {root: {fontWeight: 600}}},
      MuiTooltip: {defaultProps: {arrow: true}},
    },
  });
}
