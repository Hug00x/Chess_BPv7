/** Pedidos REST ao backend do próprio jogador (mesma origem). */

import type { BundleHistoryEntry, Inspection, WireObservations } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "content-type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // Resposta sem JSON: fica o texto do estado HTTP.
    }
    throw new ApiError(detail, response.status);
  }
  return (await response.json()) as T;
}

export const api = {
  newGame: () => request<{ game_id: string }>("/api/games", { method: "POST", body: "{}" }),
  play: (uci: string) =>
    request<{ move_id: string; san: string }>("/api/moves", {
      method: "POST",
      body: JSON.stringify({ uci }),
    }),
  resend: (messageKey: string) =>
    request<{ submitted: boolean; bundle_id?: string }>("/api/messages/resend", {
      method: "POST",
      body: JSON.stringify({ message_key: messageKey }),
    }),
  setLifetime: (lifetimeMs: number) =>
    request<{ bundle_lifetime_ms: number }>("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ bundle_lifetime_ms: lifetimeMs }),
    }),
  bundles: () => request<BundleHistoryEntry[]>("/api/bundles"),
  inspect: (bundleId: string) =>
    request<Inspection>(`/api/inspect?bundle_id=${encodeURIComponent(bundleId)}`),
};

/** Bytes de cada salto do bundle, capturados no fio pela telemetria do laboratório. */
export function wireObservations(telemetryUrl: string, bundleId: string) {
  return request<WireObservations>(
    `${telemetryUrl}/api/telemetry/bundle?bundle_id=${encodeURIComponent(bundleId)}`,
  );
}

export function setContact(telemetryUrl: string, pair: string, action: "open" | "close") {
  return fetch(`${telemetryUrl}/api/telemetry/contacts/${pair}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ action }),
  }).then(async (response) => {
    if (!response.ok) {
      const body = (await response.json().catch(() => ({}))) as { detail?: string };
      throw new ApiError(body.detail ?? response.statusText, response.status);
    }
  });
}
