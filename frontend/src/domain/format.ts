/** Formatação de tempos, tamanhos e identificadores (pt-PT). */

const MS_PER_SECOND = 1_000;
const SECONDS_PER_MINUTE = 60;
const MINUTES_PER_HOUR = 60;
const SUB_SECOND_LIMIT_MS = 1_000;
const DECIMAL_LIMIT_S = 10;

export function formatDuration(ms: number): string {
  const sign = ms < 0 ? "−" : "";
  const value = Math.abs(ms);
  if (value < SUB_SECOND_LIMIT_MS) return `${sign}${Math.round(value)} ms`;
  const seconds = value / MS_PER_SECOND;
  if (seconds < DECIMAL_LIMIT_S) return `${sign}${seconds.toFixed(1).replace(".", ",")} s`;
  if (seconds < SECONDS_PER_MINUTE) return `${sign}${Math.round(seconds)} s`;
  const minutes = Math.floor(seconds / SECONDS_PER_MINUTE);
  const rest = Math.round(seconds % SECONDS_PER_MINUTE);
  if (minutes < MINUTES_PER_HOUR) return `${sign}${minutes} min${rest ? ` ${rest} s` : ""}`;
  const hours = Math.floor(minutes / MINUTES_PER_HOUR);
  return `${sign}${hours} h ${minutes % MINUTES_PER_HOUR} min`;
}

const clockFormat = new Intl.DateTimeFormat("pt-PT", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  fractionalSecondDigits: 3,
  hour12: false,
});

export function formatClock(tsMs: number): string {
  return clockFormat.format(new Date(tsMs));
}

export function formatBytes(bytes: number): string {
  return `${bytes.toLocaleString("pt-PT")} B`;
}

export function formatNumber(value: number): string {
  return value.toLocaleString("pt-PT");
}

/** ``dtn://earth/chess-850432054396-0`` -> origem, timestamp DTN e sequência. */
export function splitBundleId(bundleId: string): { source: string; timestamp: string; seq: string } {
  const match = /^(.*)-(\d+)-(\d+)$/.exec(bundleId);
  if (!match) return { source: bundleId, timestamp: "", seq: "" };
  return { source: match[1] ?? "", timestamp: match[2] ?? "", seq: match[3] ?? "" };
}

/** Forma curta e ainda única dentro de uma partida: ``earth · …054396-0``. */
export function shortBundleId(bundleId: string): string {
  const { source, timestamp, seq } = splitBundleId(bundleId);
  const host = /^dtn:\/\/([^/]+)/.exec(source)?.[1] ?? source;
  if (!timestamp) return bundleId;
  return `${host} · …${timestamp.slice(-6)}-${seq}`;
}
