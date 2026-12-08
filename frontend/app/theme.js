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
    shape: {borderRadius: 4},
    transitions: {easing: {easeInOut: "cubic-bezier(.45,0,.2,1)", easeOut: "cubic-bezier(.22,1,.36,1)", easeIn: "cubic-bezier(.4,0,1,1)", sharp: "cubic-bezier(.4,0,.6,1)"}},
    typography: {
      fontFamily: '"Inter","Segoe UI Variable","Segoe UI",system-ui,sans-serif',
      h1: {fontWeight: 800, letterSpacing: "-0.035em", lineHeight: 1.04},
      h2: {fontWeight: 750, letterSpacing: "-0.025em"},
      h3: {fontWeight: 700, letterSpacing: "-0.015em"},
      h4: {fontWeight: 700}, h5: {fontWeight: 700}, h6: {fontWeight: 650},
      button: {textTransform: "none", fontWeight: 650},
    },
    components: {
      MuiCssBaseline: {styleOverrides: {html: {scrollBehavior: "smooth"}, body: {WebkitFontSmoothing: "antialiased", transition: "background-color .35s ease, color .35s ease"},
        "@media (prefers-reduced-motion: reduce)": {"*, *::before, *::after": {animationDuration: ".001ms !important", transitionDuration: ".001ms !important", scrollBehavior: "auto !important"}}}},
      MuiPaper: {styleOverrides: {root: {backgroundImage: "none", borderRadius: 16, transition: "background-color .35s ease, border-color .35s ease, box-shadow .4s ease, transform .5s cubic-bezier(.22,1,.36,1)"}}},
      MuiAppBar: {styleOverrides: {root: {borderRadius: 0, transition: "background-color .35s ease, border-color .35s ease"}}},
      MuiTab: {styleOverrides: {root: {transition: "color .25s ease, opacity .25s ease"}}},
      MuiButton: {defaultProps: {disableElevation: true}, styleOverrides: {root: {borderRadius: 12}}},
      MuiAlert: {styleOverrides: {root: {borderRadius: 14}}},
      MuiDialog: {styleOverrides: {paper: {borderRadius: 20}}},
      MuiAccordion: {styleOverrides: {root: {borderRadius: 14, "&:before": {display: "none"}}}},
      MuiTooltip: {defaultProps: {arrow: true}, styleOverrides: {tooltip: {borderRadius: 8}}},
      MuiChip: {styleOverrides: {root: {fontWeight: 600}}},
    },
  });
}
