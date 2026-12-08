"use client";
import {useCallback, useEffect, useRef, useState} from "react";
import {api} from "../lib/api";

const KEY = "atlas-history-v1";
const load = () => { try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch { return []; } };

/** idle | running | done | error, plus a persisted history of questions (pin / remove / clear). */
export function useAsk() {
  const [state, setState] = useState({phase: "idle"});
  const [history, setHistory] = useState([]);
  const [elapsed, setElapsed] = useState(0);
  const abort = useRef(null);

  useEffect(() => setHistory(load()), []);
  const saveHistory = (next) => { setHistory(next); try { localStorage.setItem(KEY, JSON.stringify(next.slice(0, 60))); } catch {} };

  useEffect(() => {
    if (state.phase !== "running") return;
    const start = Date.now();
    setElapsed(0);
    const t = setInterval(() => setElapsed((Date.now() - start) / 1000), 200);
    return () => clearInterval(t);
  }, [state.phase]);

  const run = useCallback(async (query, mode = "ask", providers = [], compare = null) => {
    const q = query.trim();
    if (q.length < 2) return;
    abort.current?.abort();
    const controller = (abort.current = new AbortController());
    setState({phase: "running", mode, query: q, providers, compare});
    const started = performance.now();
    try {
      const data = await (mode === "ask" ? api.ask(q, controller.signal, providers, compare) : api.search(q, controller.signal));
      const roundTrip = performance.now() - started;
      setState({phase: "done", mode, query: q, providers, compare, data, trace: null, roundTrip});
      setHistory((h) => {
        const entry = {id: crypto.randomUUID(), q, mode, ts: Date.now(), pinned: false, intent: data.understanding?.intent, cached: !!data.served_from_cache, ms: Math.round(roundTrip)};
        const next = [entry, ...h.filter((x) => !(x.q === q && x.mode === mode && !x.pinned))].slice(0, 60);
        try { localStorage.setItem(KEY, JSON.stringify(next)); } catch {}
        return next;
      });
      if (mode === "ask" && data.request_id && !data.served_from_cache) {
        api.trace(data.request_id, controller.signal).then((trace) => setState((s) => (s.data === data ? {...s, trace} : s))).catch(() => {});
      }
    } catch (e) {
      if (e.kind === "cancelled") return;
      setState({phase: "error", mode, query: q, providers, compare, error: e});
    }
  }, []);

  const cancel = useCallback(() => { abort.current?.abort(); setState({phase: "idle"}); }, []);
  const reset = useCallback(() => { abort.current?.abort(); setState({phase: "idle"}); }, []);
  return {state, elapsed, run, cancel, reset, history,
    pin: (id) => saveHistory(history.map((h) => (h.id === id ? {...h, pinned: !h.pinned} : h))),
    remove: (id) => saveHistory(history.filter((h) => h.id !== id)),
    clear: () => saveHistory(history.filter((h) => h.pinned))};
}
