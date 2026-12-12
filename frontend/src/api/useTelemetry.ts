import { useCallback, useState } from "react";
import { type SocketStatus, useReconnectingSocket, websocketUrl } from "./socket";
import type { BpaLogEvent, LabSnapshot } from "./types";

const EVENT_WINDOW = 400;

type TelemetryMessage =
  | { type: "hello"; snapshot: LabSnapshot }
  | { type: "state"; snapshot: LabSnapshot }
  | { type: "event"; event: BpaLogEvent };

export interface Telemetry {
  snapshot: LabSnapshot | null;
  events: BpaLogEvent[];
  status: SocketStatus;
}

/**
 * Telemetria do laboratório (opcional). Só observa os BPAs; nunca transporta jogadas.
 * Sem `telemetryUrl` a interface continua a funcionar só com a informação local.
 */
export function useTelemetry(telemetryUrl: string | null): Telemetry {
  const [snapshot, setSnapshot] = useState<LabSnapshot | null>(null);
  const [events, setEvents] = useState<BpaLogEvent[]>([]);

  const onMessage = useCallback((raw: unknown) => {
    const message = raw as TelemetryMessage;
    if (message.type === "hello") {
      setSnapshot(message.snapshot);
      setEvents(message.snapshot.events.slice(-EVENT_WINDOW));
    } else if (message.type === "state") {
      setSnapshot(message.snapshot);
    } else if (message.type === "event") {
      setEvents((current) => [...current, message.event].slice(-EVENT_WINDOW));
    }
  }, []);

  const url = telemetryUrl ? websocketUrl(telemetryUrl, "/api/telemetry/live") : null;
  const status = useReconnectingSocket(url, onMessage);
  return { snapshot: status === "open" ? snapshot : null, events, status };
}
