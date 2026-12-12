import { useCallback, useState } from "react";
import { type SocketStatus, useReconnectingSocket, websocketUrl } from "./socket";
import type { AppEvent, GameState } from "./types";

const EVENT_WINDOW = 400;

type LiveMessage =
  | { type: "hello"; state: GameState; events: AppEvent[] }
  | { type: "state"; state: GameState }
  | { type: "events"; events: AppEvent[] };

export interface GameLive {
  state: GameState | null;
  events: AppEvent[];
  status: SocketStatus;
}

/** Estado e eventos do backend local, empurrados por WebSocket (/api/live). */
export function useGameLive(): GameLive {
  const [state, setState] = useState<GameState | null>(null);
  const [events, setEvents] = useState<AppEvent[]>([]);

  const onMessage = useCallback((raw: unknown) => {
    const message = raw as LiveMessage;
    if (message.type === "hello") {
      setState(message.state);
      setEvents(message.events.slice(-EVENT_WINDOW));
    } else if (message.type === "state") {
      setState(message.state);
    } else if (message.type === "events") {
      setEvents((current) => mergeEvents(current, message.events));
    }
  }, []);

  const status = useReconnectingSocket(websocketUrl(window.location.href, "/api/live"), onMessage);
  return { state, events, status };
}

function mergeEvents(current: AppEvent[], incoming: AppEvent[]): AppEvent[] {
  const known = new Set(current.map((event) => event.event_id));
  const fresh = incoming.filter((event) => !known.has(event.event_id));
  return [...current, ...fresh].slice(-EVENT_WINDOW);
}
