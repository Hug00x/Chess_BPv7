/** Frase de estado da partida, derivada só do estado do backend local. */

import type { GameState, Pending } from "../../api/types";
import { formatDuration } from "../../domain/format";
import { COLOR_LABEL, NODE_LABEL, nodeOfEid, type Tone } from "../../domain/labels";

export interface StatusLine {
  tone: Tone;
  title: string;
  detail: string;
}

const TERMINATION_LABEL: Record<string, string> = {
  checkmate: "xeque-mate",
  stalemate: "afogamento",
  insufficient_material: "material insuficiente",
  seventyfive_moves: "regra dos 75 lances",
  fivefold_repetition: "repetição quíntupla",
};

export function describeStatus(state: GameState, nowMs: number): StatusLine {
  const game = state.game;
  const remote = NODE_LABEL[nodeOfEid(state.node.remote_eid) ?? "relay"];
  const ownColor = COLOR_LABEL[state.node.color];
  if (!game) {
    return {
      tone: "neutral",
      title: "Sem partida em curso",
      detail: `Uma partida nova viaja num bundle até à ${remote} e só começa depois do ACK.`,
    };
  }
  if (game.status === "finished") {
    const how = TERMINATION_LABEL[game.termination ?? ""] ?? game.termination ?? "";
    return { tone: "neutral", title: `Partida terminada · ${game.result ?? ""}`, detail: how };
  }
  const pending = state.pending.find((item) => item.kind === "move") ?? state.pending[0];
  if (game.status === "awaiting_peer") {
    return {
      tone: pending?.ack_timed_out ? "failure" : "stored",
      title: "À espera da confirmação da partida",
      detail: pending ? pendingDetail(pending, nowMs) : `A aguardar o bundle da ${remote}.`,
    };
  }
  if (pending?.kind === "move") {
    return {
      tone: pending.all_lifetimes_elapsed || pending.ack_timed_out ? "failure" : "stored",
      title: `${ownColor} · ${pending.san ?? pending.uci ?? ""} · ${
        pending.all_lifetimes_elapsed ? "lifetime esgotado" : "a aguardar ACK"
      }`,
      detail: pendingDetail(pending, nowMs),
    };
  }
  if (game.my_turn) {
    return {
      tone: state.node.color === "white" ? "earth" : "moon",
      title: `A sua vez · ${ownColor}`,
      detail: game.check_square ? "O seu rei está em xeque." : "Escolha uma peça para ver as casas legais.",
    };
  }
  return {
    tone: "neutral",
    title: `Vez das ${COLOR_LABEL[game.turn].toLowerCase()}`,
    detail: `À espera do bundle da ${remote}. O tabuleiro não muda até ele chegar.`,
  };
}

function pendingDetail(pending: Pending, nowMs: number): string {
  const latest = pending.transmissions.at(-1);
  if (!latest) return "Ainda não foi aceite pelo BPA local; será submetida quando voltar.";
  const waited = formatDuration(nowMs - latest.submitted_ms);
  const left = latest.expires_ms - nowMs;
  const lifetime = left > 0 ? `lifetime restante ${formatDuration(left)}` : "lifetime esgotado (inferido)";
  const attempts = pending.attempts > 1 ? ` · ${pending.attempts} tentativas` : "";
  const timeout = pending.ack_timed_out ? " · timeout da aplicação" : "";
  return `Enviada há ${waited} · ${lifetime}${attempts}${timeout}`;
}
