import { useEffect, useRef, useState } from "react";

const TICK_MS = 250;

/** Hora do servidor, avançada localmente a cada 250 ms (evita desvios do relógio do browser). */
export function useServerNow(serverTimeMs: number | undefined): number {
  const offset = useRef(0);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (serverTimeMs !== undefined) offset.current = serverTimeMs - Date.now();
  }, [serverTimeMs]);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now() + offset.current), TICK_MS);
    return () => window.clearInterval(timer);
  }, []);
  return now;
}

export function useHashView<T extends string>(views: Record<string, T>, fallback: T): [T, (view: T) => void] {
  const read = () => views[window.location.hash] ?? fallback;
  const [view, setView] = useState<T>(read);
  useEffect(() => {
    const onHash = () => setView(read());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  });
  const change = (next: T) => {
    const hash = Object.entries(views).find(([, value]) => value === next)?.[0] ?? "";
    window.location.hash = hash;
    setView(next);
  };
  return [view, change];
}
