import type { ReactNode } from "react";
import type { AppEvent, BpaLogEvent, NodeName } from "../../api/types";
import { formatClock, shortBundleId } from "../../domain/format";
import { APP_EVENT_LABEL, BPA_EVENT_LABEL, MESSAGE_KIND_LABEL, NODE_LABEL, REJECTION_LABEL } from "../../domain/labels";
import { Route } from "../Route";

const DEFAULT_LIMIT = 9;
/** Eventos dos BPAs demasiado internos para o registo resumido. */
const QUIET_BPA_EVENTS = new Set([
  "forward_attempt",
  "removed",
  "previous_node_updated",
  "local_delivery",
  "session_up",
  "session_down",
]);
const QUIET_APP_EVENTS = new Set(["bpa_store_added", "bpa_store_removed", "bpa_connection"]);
/** Tentativas que o dtnd repete enquanto não há contacto: no registo resumido, uma linha com contador. */
const RETRY_EVENTS = new Set(["forward_failed", "waiting"]);

interface Entry {
  key: string;
  ts: number;
  kind: string;
  tone: string;
  where: ReactNode;
  what: string;
}

export function EventLog({
  appEvents,
  labEvents,
  limit = DEFAULT_LIMIT,
  verbose = false,
}: {
  appEvents: AppEvent[];
  labEvents: BpaLogEvent[];
  limit?: number;
  verbose?: boolean;
}) {
  // O log do BPA de origem chega antes de o payload ser conhecido: etiqueta-se pelo mesmo bundle.
  const messages = new Map(
    labEvents.flatMap((event) => (event.bundle_id && event.message ? [[event.bundle_id, event.message] as const] : [])),
  );
  const entries: Entry[] = [
    ...appEvents
      .filter((event) => verbose || !QUIET_APP_EVENTS.has(event.kind))
      .map((event) => {
        const label = APP_EVENT_LABEL[event.kind] ?? { text: event.kind, tone: "neutral" };
        return {
          key: `app-${event.event_id}`,
          ts: event.ts_ms,
          kind: label.text,
          tone: label.tone,
          where: "aplicação",
          what: describeAppEvent(event),
        };
      }),
    ...(verbose ? labEvents.map((event) => ({ event, repeats: 1 })) : collapseRetries(labEvents))
      .filter(({ event }) => verbose || !QUIET_BPA_EVENTS.has(event.kind))
      .map(({ event, repeats }, index) => {
        const label = BPA_EVENT_LABEL[event.kind] ?? { text: event.kind, tone: "neutral" };
        return {
          key: `bpa-${event.ts_ms}-${index}`,
          ts: event.ts_ms,
          kind: repeats > 1 ? `${label.text} ×${repeats}` : label.text,
          tone: label.tone,
          where: whereOf(event),
          what: describeBpaEvent({ ...event, message: event.message ?? messages.get(event.bundle_id ?? "") }),
        };
      }),
  ]
    .sort((a, b) => a.ts - b.ts)
    .slice(-limit);

  if (entries.length === 0) {
    return <p className="event-log-empty">Sem eventos. Cada passo de cada bundle aparece aqui, com a hora real.</p>;
  }
  return (
    <ol className="event-log data" aria-live="polite">
      {entries.map((entry) => (
        <li key={entry.key} className={`tone-${entry.tone}`}>
          <span className="event-time">{formatClock(entry.ts)}</span>
          <span className="event-kind">{entry.kind}</span>
          <span className="event-what">{entry.what}</span>
          <span className="event-where">{entry.where}</span>
        </li>
      ))}
    </ol>
  );
}

function describeAppEvent(event: AppEvent): string {
  const detail = event.detail;
  if (event.kind === "message_rejected") {
    return REJECTION_LABEL[String(detail.reason)] ?? String(detail.reason ?? "");
  }
  if (event.kind === "move_played" || event.kind === "move_applied") {
    return `${String(detail.san ?? "")} · seq ${String(detail.seq ?? "")}`;
  }
  if (event.kind === "bpa_connection") {
    return `${String(detail.channel)} ${detail.connected ? "ligado" : "desligado"}`;
  }
  const kind = detail.message_kind ?? detail.message_type;
  if (typeof kind === "string" && MESSAGE_KIND_LABEL[kind]) {
    const seq = typeof detail.seq === "number" ? detail.seq : Number(event.reference?.split(":").at(-1));
    return Number.isInteger(seq) && kind !== "new_game" && kind !== "ack_new_game"
      ? `${MESSAGE_KIND_LABEL[kind]} · seq ${seq}`
      : MESSAGE_KIND_LABEL[kind];
  }
  return event.bundle_id ? shortBundleId(event.bundle_id) : (event.reference ?? "");
}

/** Mantém só a última tentativa de cada (nó, tipo, bundle) e conta quantas houve. */
function collapseRetries(events: BpaLogEvent[]): { event: BpaLogEvent; repeats: number }[] {
  const latest = new Map<string, { event: BpaLogEvent; repeats: number }>();
  const rows: { event: BpaLogEvent; repeats: number }[] = [];
  for (const event of events) {
    if (!RETRY_EVENTS.has(event.kind)) {
      rows.push({ event, repeats: 1 });
      continue;
    }
    const key = `${event.node}|${event.kind}|${event.bundle_id}`;
    const previous = latest.get(key);
    latest.set(key, { event, repeats: (previous?.repeats ?? 0) + 1 });
  }
  return [...rows, ...latest.values()];
}

function whereOf(event: BpaLogEvent): ReactNode {
  if (event.kind === "on_wire") {
    return <Route from={event.detail.from as NodeName | null} to={event.detail.to as NodeName | null} />;
  }
  return event.node ? NODE_LABEL[event.node] : "?";
}

function describeBpaEvent(event: BpaLogEvent): string {
  const message = event.message;
  const label = message?.type === "move"
    ? `jogada ${message.move ?? ""} · seq ${message.seq ?? ""}`
    : message?.type === "ack"
      ? `ACK · seq ${message.seq ?? ""}`
      : message?.type === "new_game"
        ? "nova partida"
        : event.bundle_id
          ? shortBundleId(event.bundle_id)
          : String(event.detail.peer ?? "");
  const duration = typeof event.detail.duration_ms === "number" ? ` · ${event.detail.duration_ms.toFixed(1)} ms` : "";
  const size = event.kind === "on_wire" && typeof event.detail.bytes === "number" ? ` · ${event.detail.bytes} B` : "";
  return `${label}${duration}${size}`;
}
