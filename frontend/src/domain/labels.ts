/** Textos da interface para os identificadores do backend e do dtnd. */

import type { Color, NodeName } from "../api/types";

export const COLOR_LABEL: Record<Color, string> = { white: "Brancas", black: "Pretas" };

export const NODE_LABEL: Record<NodeName, string> = {
  earth: "Terra",
  relay: "Satélite",
  moon: "Lua",
};

export function nodeOfEid(eid: string | null | undefined): NodeName | null {
  const host = /^dtn:\/\/([^/]+)/.exec(eid ?? "")?.[1];
  return host === "earth" || host === "relay" || host === "moon" ? host : null;
}

export type Tone = "earth" | "moon" | "open" | "stored" | "failure" | "neutral";

interface EventLabel {
  text: string;
  tone: Tone;
}

/** Eventos do backend local (dtn_chess.game.model.EventKind). */
export const APP_EVENT_LABEL: Record<string, EventLabel> = {
  game_created: { text: "Nova partida criada", tone: "neutral" },
  game_accepted: { text: "Partida aceite", tone: "open" },
  game_confirmed: { text: "Partida confirmada", tone: "open" },
  game_superseded: { text: "Partida substituída", tone: "neutral" },
  game_finished: { text: "Partida terminada", tone: "neutral" },
  move_played: { text: "Jogada local", tone: "neutral" },
  move_applied: { text: "Jogada aplicada", tone: "open" },
  bundle_submitted: { text: "Submetido ao BPA", tone: "neutral" },
  bundle_submit_failed: { text: "BPA indisponível", tone: "failure" },
  bundle_delivered: { text: "Entregue pelo BPA", tone: "open" },
  ack_received: { text: "ACK recebido", tone: "open" },
  ack_duplicate: { text: "ACK repetido", tone: "neutral" },
  implicit_ack: { text: "ACK implícito", tone: "open" },
  duplicate_detected: { text: "Duplicado ignorado", tone: "stored" },
  message_rejected: { text: "Mensagem rejeitada", tone: "failure" },
  ack_timeout: { text: "Timeout da aplicação", tone: "failure" },
  bpa_store_added: { text: "No armazenamento local", tone: "stored" },
  bpa_store_removed: { text: "Saiu do armazenamento local", tone: "neutral" },
  bpa_connection: { text: "Ligação ao BPA", tone: "neutral" },
  test_hook: { text: "Instrumentação de teste", tone: "stored" },
};

/** Eventos observados nos logs dos BPAs (dtn_chess.telemetry.logparse.BpaEventKind). */
export const BPA_EVENT_LABEL: Record<string, EventLabel> = {
  submitted: { text: "SUBMITTED", tone: "neutral" },
  received: { text: "RECEIVED", tone: "open" },
  forward_attempt: { text: "FORWARDING", tone: "neutral" },
  forwarded: { text: "FORWARDED", tone: "open" },
  forward_failed: { text: "CONTACT FAILED", tone: "failure" },
  waiting: { text: "STORED", tone: "stored" },
  local_delivery: { text: "LOCAL DELIVERY", tone: "open" },
  delivered: { text: "DELIVERED", tone: "open" },
  expired: { text: "EXPIRED", tone: "failure" },
  removed: { text: "REMOVED", tone: "neutral" },
  previous_node_updated: { text: "PREVIOUS NODE", tone: "neutral" },
  session_up: { text: "SESSION UP", tone: "open" },
  session_down: { text: "SESSION DOWN", tone: "neutral" },
  // Não vem do log: transferência TCPCLv4 completa vista pelo tcpdump do satélite.
  on_wire: { text: "TCPCL XFER", tone: "open" },
};

export const REJECTION_LABEL: Record<string, string> = {
  malformed_payload: "payload inválido",
  wrong_source: "origem inesperada",
  unknown_game: "partida desconhecida",
  stale_game: "partida antiga",
  older_than_current_game: "mais antiga do que a partida atual",
  player_mismatch: "cor do jogador incoerente",
  unsupported_position: "posição não suportada",
  game_finished: "partida terminada",
  conflict: "conflito: outro conteúdo para a mesma sequência",
  future_seq: "sequência do futuro (fora de ordem)",
  wrong_turn: "não é a vez desse jogador",
  fen_before_mismatch: "FEN antes não coincide",
  illegal_move: "jogada ilegal",
  fen_after_mismatch: "FEN depois não coincide",
  ack_unknown_reference: "ACK de jogada desconhecida",
  ack_fen_mismatch: "ACK com FEN diferente",
};

export const DECISION_LABEL: Record<string, string> = {
  applied: "aplicada",
  bundle_already_processed: "bundle já processado",
  duplicate_reacked: "duplicado · ACK repetido",
  game_accepted: "partida aceite",
  game_duplicate_reacked: "partida repetida · ACK repetido",
  ack_accepted: "ACK aceite",
  ack_duplicate: "ACK repetido",
  rejected: "rejeitada",
};

export const TRANSMISSION_REASON_LABEL: Record<string, string> = {
  initial: "envio inicial",
  manual_resend: "reenvio manual",
  duplicate_reack: "ACK repetido",
  recovery: "recuperação após falha do BPA",
  test_hook: "instrumentação",
};

/** Restrições do BundlePack do dtn7-rs, tal como aparecem em /status/store. */
export const CONSTRAINT_LABEL: Record<string, string> = {
  DispatchPending: "a despachar",
  ForwardPending: "à espera de encaminhamento",
  ReassemblyPending: "a remontar",
  Contraindicated: "sem contacto",
  LocalEndpoint: "entrega local",
  Deleted: "apagado",
};

export const MESSAGE_KIND_LABEL: Record<string, string> = {
  new_game: "Nova partida",
  move: "Jogada",
  ack_move: "ACK",
  ack_new_game: "ACK da partida",
  ack: "ACK",
  test_raw: "Teste",
};
