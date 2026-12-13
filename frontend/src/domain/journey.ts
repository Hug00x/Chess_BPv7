/**
 * Percurso de cada bundle entre Terra, satélite e Lua, derivado só de factos:
 *
 * - eventos do backend local (submissão, saída do armazenamento local, entrega, ACK);
 * - eventos dos logs dos três BPAs, transferências TCPCLv4 vistas no fio e o
 *   conteúdo dos armazenamentos (telemetria).
 *
 * Sem telemetria, o que acontece depois de o bundle sair do BPA local não é
 * observável: o percurso fica marcado como «inferido» até chegar o ACK. Um ACK
 * enviado não recebe resposta, por isso sem telemetria deixa de ser mostrado
 * pouco depois de sair do BPA local.
 */

import type { AppEvent, BpaLogEvent, LabSnapshot, Move } from "../api/types";
import { nodeOfEid } from "./labels";

export type Endpoint = "earth" | "moon";

export const STAGES = ["origin", "uplink", "relay", "downlink", "destination"] as const;
export type Stage = (typeof STAGES)[number];

/** Posição de cada etapa no eixo origem -> destino (0 = origem, 1 = destino). */
export const STAGE_FRACTION: Record<Stage, number> = {
  origin: 0,
  uplink: 0.25,
  relay: 0.5,
  downlink: 0.75,
  destination: 1,
};

export interface Journey {
  bundleId: string;
  from: Endpoint;
  to: Endpoint;
  kind: string;
  label: string;
  /** Sequência da jogada (ou da jogada confirmada, num ACK), quando conhecida. */
  seq: number | null;
  stage: Stage;
  /** Armazenado à espera de contacto (âmbar). */
  waiting: boolean;
  expired: boolean;
  delivered: boolean;
  /** A etapa atual foi vista pela telemetria (e não apenas inferida localmente). */
  observed: boolean;
  lastUpdateMs: number;
  /** Fim do lifetime (criação + lifetime), quando conhecido: depois disso o bundle já não existe. */
  expiresMs: number | null;
}

export interface JourneyInput {
  localNode: Endpoint;
  /** Só os bundles desta partida (os eventos antigos ficam guardados no SQLite). */
  gameId: string | null;
  appEvents: AppEvent[];
  labEvents: BpaLogEvent[];
  lab: LabSnapshot | null;
  moves: Move[];
  nowMs: number;
  /** Quanto tempo um percurso terminado continua visível. */
  retainMs: number;
}

const WAITING_CONSTRAINTS = new Set(["ForwardPending", "Contraindicated"]);
/** Mensagens a que a aplicação espera resposta (ACK); as restantes não têm confirmação. */
const AWAITS_ANSWER = new Set(["move", "new_game"]);

const CHESS_BUNDLE = /^dtn:\/\/(earth|moon)\/chess-\d+-\d+$/;

export function isChessBundle(bundleId: string): boolean {
  return CHESS_BUNDLE.test(bundleId);
}

function endpointOf(bundleId: string): Endpoint | null {
  const node = nodeOfEid(bundleId);
  return node === "earth" || node === "moon" ? node : null;
}

export function otherEndpoint(node: Endpoint): Endpoint {
  return node === "earth" ? "moon" : "earth";
}

export function stageIndex(stage: Stage): number {
  return STAGES.indexOf(stage);
}

/** Fração no eixo do ecrã, com a Terra sempre à esquerda e a Lua à direita. */
export function screenFraction(journey: Pick<Journey, "from">, stage: Stage): number {
  const fraction = STAGE_FRACTION[stage];
  return journey.from === "earth" ? fraction : 1 - fraction;
}

const ACK_PREFIX = "ack_";

/**
 * Mensagem a que um ACK responde: a jogada com a mesma sequência (ou a nova
 * partida) que viajou no sentido contrário. No ecrã o ACK só parte depois de ela
 * chegar, porque no laboratório os dois saltos acontecem no mesmo milissegundo.
 */
export function causeOf(journey: Journey, journeys: readonly Journey[]): Journey | undefined {
  if (!journey.kind.startsWith(ACK_PREFIX)) return undefined;
  const answered = journey.kind.slice(ACK_PREFIX.length);
  return journeys.find(
    (other) =>
      other.kind === answered &&
      other.from === journey.to &&
      (answered !== "move" || (other.seq !== null && other.seq === journey.seq)),
  );
}

export function deriveJourneys(input: JourneyInput): Journey[] {
  const journeys = new Map<string, Journey>();
  const remote = otherEndpoint(input.localNode);
  const sanBySeq = new Map(input.moves.map((move) => [move.seq, move.san]));

  const ensure = (bundleId: string, seed: Partial<Journey>, tsMs: number): Journey => {
    let journey = journeys.get(bundleId);
    if (journey && journey.kind === "other" && seed.kind) {
      // O primeiro evento do log pode chegar antes de se conhecer o payload.
      journey.kind = seed.kind;
      journey.label = seed.label ?? journey.label;
      journey.seq = seed.seq ?? journey.seq;
    }
    if (!journey) {
      const from = seed.from ?? endpointOf(bundleId) ?? remote;
      journey = {
        bundleId,
        from,
        to: otherEndpoint(from),
        kind: seed.kind ?? "other",
        label: seed.label ?? "bundle",
        seq: seed.seq ?? null,
        stage: "origin",
        waiting: false,
        expired: false,
        delivered: false,
        observed: false,
        lastUpdateMs: tsMs,
        expiresMs: null,
      };
      journeys.set(bundleId, journey);
    }
    return journey;
  };

  const advance = (journey: Journey, stage: Stage, tsMs: number, observed: boolean) => {
    if (stageIndex(stage) > stageIndex(journey.stage)) {
      journey.stage = stage;
      journey.waiting = false;
      journey.observed = observed;
    } else if (stage === journey.stage && observed) {
      journey.observed = true;
    }
    if (stage === "destination") journey.delivered = true;
    journey.lastUpdateMs = Math.max(journey.lastUpdateMs, tsMs);
  };

  const inGame = (gameId: string | null | undefined) => !input.gameId || !gameId || gameId === input.gameId;
  // A telemetria pode não saber a partida de um bundle (resumo do payload em falta);
  // o backend local sabe, e um bundle de outra partida não volta a ser desenhado.
  const otherGames = new Set(
    input.appEvents.flatMap((event) => (event.bundle_id && !inGame(event.game_id) ? [event.bundle_id] : [])),
  );
  const shown = (bundleId: string, gameId: string | null | undefined) =>
    isChessBundle(bundleId) && !otherGames.has(bundleId) && inGame(gameId);

  // 1) Factos do backend local.
  const outgoingByReference = new Map<string, Journey[]>();
  for (const event of input.appEvents) {
    if (!inGame(event.game_id)) continue;
    if (event.kind === "bundle_submitted" && event.bundle_id) {
      const kind = String(event.detail.message_kind ?? "other");
      const seq = seqOfReference(event.reference);
      const journey = ensure(
        event.bundle_id,
        { from: input.localNode, kind, seq, label: labelFor(kind, seq, sanBySeq) },
        event.ts_ms,
      );
      advance(journey, "origin", event.ts_ms, false);
      journey.expiresMs = expiryOf(event);
      const reference = event.reference ?? "";
      outgoingByReference.set(reference, [...(outgoingByReference.get(reference) ?? []), journey]);
    } else if (event.kind === "bpa_store_removed" && event.bundle_id) {
      const journey = journeys.get(event.bundle_id);
      if (journey && journey.from === input.localNode) advance(journey, "uplink", event.ts_ms, false);
    } else if (event.kind === "bundle_delivered" && event.bundle_id) {
      const kind = String(event.detail.message_kind ?? event.detail.message_type ?? "other");
      const seq = typeof event.detail.seq === "number" ? event.detail.seq : null;
      const journey = ensure(
        event.bundle_id,
        { from: remote, kind, seq, label: labelFor(kind, seq, sanBySeq) },
        event.ts_ms,
      );
      advance(journey, "destination", event.ts_ms, true);
    } else if (event.kind === "ack_received" || event.kind === "implicit_ack") {
      for (const journey of outgoingByReference.get(acknowledgedKey(event)) ?? []) {
        if (!journey.expired) advance(journey, "destination", event.ts_ms, false);
      }
    }
  }

  // 2) Factos observados nos logs dos BPAs (só bundles do jogo; as sondas usam /lab).
  for (const event of input.labEvents) {
    if (!event.bundle_id || !shown(event.bundle_id, event.message?.game_id)) continue;
    const journey = ensure(event.bundle_id, seedFromSummary(event, sanBySeq), event.ts_ms);
    applyLabEvent(journey, event, advance);
  }

  // 3) O que cada armazenamento contém agora (verdade mais recente da telemetria).
  if (input.lab) {
    for (const stored of input.lab.nodes.relay?.store ?? []) {
      if (!shown(stored.bundle_id, stored.message?.game_id)) continue;
      const journey = ensure(
        stored.bundle_id,
        seedFromSummary({ bundle_id: stored.bundle_id, message: stored.message }, sanBySeq),
        stored.first_seen_ms,
      );
      advance(journey, "relay", stored.first_seen_ms, true);
      journey.expiresMs ??= stored.expires_ms ?? null;
      if (journey.stage === "relay") {
        journey.waiting ||= stored.constraints.some((name) => WAITING_CONSTRAINTS.has(name));
      }
    }
  }

  // Sem telemetria, um ACK que já saiu do BPA local deixa de ser observável.
  const beyondObservation = (journey: Journey) =>
    !input.lab && journey.from === input.localNode && !AWAITS_ANSWER.has(journey.kind) && journey.stage !== "origin";

  return [...journeys.values()]
    .filter((journey) => {
      if (journey.delivered || journey.expired || beyondObservation(journey)) {
        return input.nowMs - journey.lastUpdateMs <= input.retainMs;
      }
      return journey.expiresMs === null || input.nowMs <= journey.expiresMs + input.retainMs;
    })
    .sort((a, b) => a.lastUpdateMs - b.lastUpdateMs);
}

function expiryOf(event: AppEvent): number | null {
  const { creation_ms: creation, lifetime_ms: lifetime } = event.detail;
  return typeof creation === "number" && typeof lifetime === "number" ? creation + lifetime : null;
}

function applyLabEvent(
  journey: Journey,
  event: BpaLogEvent,
  advance: (journey: Journey, stage: Stage, tsMs: number, observed: boolean) => void,
) {
  const at = event.node === "relay" ? "relay" : event.node === journey.from ? "origin" : "destination";
  switch (event.kind) {
    case "submitted":
      advance(journey, "origin", event.ts_ms, true);
      break;
    case "received":
    case "local_delivery":
    case "delivered":
      advance(journey, at, event.ts_ms, true);
      break;
    case "forwarded":
      advance(journey, at === "origin" ? "uplink" : at === "relay" ? "downlink" : at, event.ts_ms, true);
      break;
    case "on_wire":
      // Bytes vistos no fio: do satélite para a frente é a descida, senão a subida.
      advance(journey, event.detail.from === "relay" ? "downlink" : "uplink", event.ts_ms, true);
      break;
    case "waiting":
    case "forward_failed":
      advance(journey, at, event.ts_ms, true);
      if (journey.stage === at) journey.waiting = true;
      break;
    case "expired":
      advance(journey, at, event.ts_ms, true);
      journey.expired = true;
      journey.waiting = false;
      break;
    default:
      break;
  }
}

function seedFromSummary(
  event: Pick<BpaLogEvent, "bundle_id" | "message">,
  sanBySeq: Map<number, string>,
): Partial<Journey> {
  const message = event.message;
  if (!message?.type) return {};
  const kind = message.type === "ack" ? `ack_${message.subject ?? "move"}` : message.type;
  const seq = message.seq ?? null;
  return { kind, seq, label: labelFor(kind, seq, sanBySeq, message.move) };
}

/** SAN se a jogada já está no tabuleiro local; senão o UCI que vem no payload. */
function labelFor(kind: string, seq: number | null, sanBySeq: Map<number, string>, uci?: string): string {
  const san = seq !== null ? sanBySeq.get(seq) : undefined;
  switch (kind) {
    case "move":
      return seq !== null ? `${san ?? uci ?? "jogada"} · seq ${seq}` : "jogada";
    case "ack_move":
      return seq !== null ? `ACK · seq ${seq}` : "ACK";
    case "new_game":
      return "nova partida";
    case "ack_new_game":
      return "ACK da partida";
    case "test_raw":
      return "teste";
    default:
      return "bundle";
  }
}

/** ``move:g-…:3`` (chave do outbox) ou ``g-…:3`` (move_id) -> 3. */
function seqOfReference(reference: string | null): number | null {
  const seq = Number(reference?.split(":").at(-1));
  return Number.isInteger(seq) ? seq : null;
}

/** Chave do outbox confirmada por um ACK (explícito ou implícito). */
function acknowledgedKey(event: AppEvent): string {
  if (event.detail.subject === "new_game") return `new_game:${event.game_id ?? ""}`;
  return `move:${event.reference ?? ""}`;
}
