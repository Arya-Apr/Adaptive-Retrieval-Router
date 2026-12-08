"use client";
import {createContext, useContext, useEffect, useMemo, useState} from "react";
import {AppRouterCacheProvider} from "@mui/material-nextjs/v16-appRouter";
import {ThemeProvider} from "@mui/material/styles";
import CssBaseline from "@mui/material/CssBaseline";
import {makeTheme} from "./theme";

const ColorMode = createContext({mode: "dark", toggle: () => {}});
export const useColorMode = () => useContext(ColorMode);

export default function Providers({children}) {
  const [mode, setMode] = useState("dark");
  useEffect(() => {
    const saved = localStorage.getItem("atlas-mode");
    setMode(saved || (window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"));
  }, []);
  const value = useMemo(() => ({mode, toggle: () => setMode((m) => { const n = m === "dark" ? "light" : "dark"; localStorage.setItem("atlas-mode", n); return n; })}), [mode]);
  const theme = useMemo(() => makeTheme(mode), [mode]);
  return (
    <AppRouterCacheProvider>
      <ColorMode.Provider value={value}>
        <ThemeProvider theme={theme}><CssBaseline />{children}</ThemeProvider>
      </ColorMode.Provider>
    </AppRouterCacheProvider>
  );
}
