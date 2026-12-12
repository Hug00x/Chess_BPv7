import { useEffect, useRef, useState } from "react";

export type SocketStatus = "disabled" | "connecting" | "open" | "closed";

const FIRST_RETRY_MS = 500;
const MAX_RETRY_MS = 5_000;

/**
 * WebSocket que volta a ligar sozinho (recuo exponencial até 5 s).
 * `onMessage` recebe cada mensagem JSON; um `url` nulo desliga o socket.
 */
export function useReconnectingSocket(
  url: string | null,
  onMessage: (message: unknown) => void,
): SocketStatus {
  const [status, setStatus] = useState<SocketStatus>(url ? "connecting" : "disabled");
  const handler = useRef(onMessage);
  handler.current = onMessage;

  useEffect(() => {
    if (!url) {
      setStatus("disabled");
      return;
    }
    let socket: WebSocket | null = null;
    let retryMs = FIRST_RETRY_MS;
    let timer: number | undefined;
    let stopped = false;

    const connect = () => {
      setStatus("connecting");
      socket = new WebSocket(url);
      socket.onopen = () => {
        retryMs = FIRST_RETRY_MS;
        setStatus("open");
      };
      socket.onmessage = (event: MessageEvent<string>) => {
        handler.current(JSON.parse(event.data));
      };
      socket.onclose = () => {
        if (stopped) return;
        setStatus("closed");
        timer = window.setTimeout(connect, retryMs);
        retryMs = Math.min(retryMs * 2, MAX_RETRY_MS);
      };
    };
    connect();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      socket?.close();
    };
  }, [url]);

  return status;
}

export function websocketUrl(httpUrl: string, path: string): string {
  const url = new URL(path, httpUrl);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}
