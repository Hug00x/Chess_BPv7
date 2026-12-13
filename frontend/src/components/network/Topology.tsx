import { useCallback, useEffect, useRef, useState } from "react";
import type { ContactPair, ContactState } from "../../api/types";
import { causeOf, type Endpoint, type Journey, STAGES, STAGE_FRACTION, type Stage, screenFraction, stageIndex } from "../../domain/journey";
import { Icon } from "../Icon";
import "./network.css";

/** Uma viagem nó a nó (meio eixo) demora isto; um troço mais curto demora proporcionalmente menos. */
const HOP_TRAVEL_MS = 900;
/** Paragem breve em cada nó intermédio, para se ver o salto store-and-forward. */
const NODE_PAUSE_MS = 220;
/** Tempo de entrada do envelope no nó de origem antes de partir. */
const ENTER_MS = 260;
/** Um percurso que já mudou de etapa há mais do que isto aparece logo na etapa atual. */
const REPLAY_WINDOW_MS = HOP_TRAVEL_MS * 2 + NODE_PAUSE_MS + ENTER_MS;
/** Tempo que um envelope entregue fica visível antes de desaparecer (igual a .is-delivered em network.css). */
const DELIVERED_LINGER_MS = 1_400 + 400;
/**
 * Quanto tempo um percurso terminado tem de continuar na lista para a animação
 * acabar: a jogada atravessa o ecrã, só depois parte o ACK, e este ainda fica
 * visível um momento ao chegar.
 */
export const FINISHED_JOURNEY_SCREEN_MS = 2 * REPLAY_WINDOW_MS + DELIVERED_LINGER_MS;
/** Etapas onde o envelope pára no ecrã: os nós. As restantes (em trânsito) só se a viagem acabar lá. */
const NODE_STAGES = new Set<Stage>(["origin", "relay", "destination"]);

export type ContactView = ContactState | "unobserved";

interface TopologyProps {
  journeys: Journey[];
  contacts: Record<ContactPair, ContactView>;
  relayCount: number | null;
  localNode: Endpoint;
  size?: "compact" | "large";
  /** Controlos opcionais por ligação (Observatório). */
  renderLinkControl?: (pair: ContactPair) => React.ReactNode;
}

const CONTACT_TEXT: Record<ContactView, string> = {
  open: "contacto disponível",
  closed: "sem contacto",
  partial: "contacto parcial",
  unobserved: "contacto não observado",
};

export function Topology({ journeys, contacts, relayCount, localNode, size = "compact", renderLinkControl }: TopologyProps) {
  // Bundles cujo envelope já chegou ao destino no ecrã; um ACK espera pela sua jogada.
  const [landed, setLanded] = useState<ReadonlySet<string>>(() => new Set());
  const held = useRef(new Set<string>());
  const onLanded = useCallback(
    (bundleId: string) => setLanded((previous) => (previous.has(bundleId) ? previous : new Set(previous).add(bundleId))),
    [],
  );
  const envelopes = journeys.flatMap((journey) => {
    const cause = causeOf(journey, journeys);
    if (cause && !landed.has(cause.bundleId)) {
      held.current.add(journey.bundleId);
      return [];
    }
    return [
      <Envelope key={journey.bundleId} journey={journey} replay={held.current.has(journey.bundleId)} onLanded={onLanded} />,
    ];
  });
  return (
    <div className={`topology topology-${size}`}>
      <div className="topology-links" aria-hidden>
        <span className={`topology-link contact-${contacts["earth-sat"]}`} />
        <span className={`topology-link contact-${contacts["sat-moon"]}`} />
      </div>
      <ol className="topology-nodes">
        <NodeMarker node="earth" label="Terra" local={localNode === "earth"} />
        <NodeMarker node="relay" label="Satélite" count={relayCount} />
        <NodeMarker node="moon" label="Lua" local={localNode === "moon"} />
      </ol>
      <div className="topology-link-labels">
        {(["earth-sat", "sat-moon"] as const).map((pair) => (
          <div key={pair} className={`link-label contact-${contacts[pair]}`}>
            <span>{CONTACT_TEXT[contacts[pair]]}</span>
            {renderLinkControl?.(pair)}
          </div>
        ))}
      </div>
      <div className="topology-track">
        {envelopes}
      </div>
    </div>
  );
}

function NodeMarker({ node, label, local, count }: { node: "earth" | "relay" | "moon"; label: string; local?: boolean; count?: number | null }) {
  const icon = node === "earth" ? "earth" : node === "moon" ? "moon" : "satellite";
  return (
    <li className={`topology-node node-${node}${local ? " is-local" : ""}`}>
      <span className="node-disc">
        <Icon name={icon} size={20} />
      </span>
      <span className="node-label">{label}</span>
      {local && <span className="node-tag">este nó</span>}
      {count !== undefined && count !== null && (
        <span className={`node-store${count > 0 ? " has-bundles" : ""}`}>
          {count} {count === 1 ? "bundle" : "bundles"}
        </span>
      )}
    </li>
  );
}

interface Travel {
  index: number;
  /** Duração do troço que acabou de começar (0 quando o envelope está parado). */
  durationMs: number;
}

/** Próxima paragem a caminho de `target`: o nó seguinte, ou o próprio alvo se estiver antes dele. */
function nextStop(from: number, target: number): number {
  const node = STAGES.slice(from + 1, target).findIndex((stage) => NODE_STAGES.has(stage));
  return node === -1 ? target : from + 1 + node;
}

function segmentMs(from: number, to: number): number {
  const fractionAt = (index: number) => STAGE_FRACTION[STAGES[index] ?? "origin"];
  const distance = Math.abs(fractionAt(to) - fractionAt(from));
  return Math.round((distance / STAGE_FRACTION.relay) * HOP_TRAVEL_MS);
}

/**
 * Percurso mostrado: o envelope desliza de nó em nó a velocidade constante, com
 * uma pausa curta em cada nó, para que um salto que no laboratório dura
 * milissegundos se veja. Ao abrir a página, um bundle parado há algum tempo
 * (ex.: guardado no satélite) aparece logo onde está, sem repetir a viagem,
 * exceto se esteve retido à espera da mensagem a que responde (`replay`).
 */
function useTravel(target: number, lastUpdateMs: number, replay: boolean): Travel {
  const [travel, setTravel] = useState<Travel>(() => ({
    index: !replay && Date.now() - lastUpdateMs > REPLAY_WINDOW_MS ? target : 0,
    durationMs: 0,
  }));
  useEffect(() => {
    if (travel.index > target) {
      setTravel({ index: target, durationMs: 0 });
      return;
    }
    if (travel.index === target) return;
    const wait = travel.durationMs === 0 ? (travel.index === 0 ? ENTER_MS : 0) : travel.durationMs + NODE_PAUSE_MS;
    const timer = window.setTimeout(() => {
      const next = nextStop(travel.index, target);
      setTravel({ index: next, durationMs: segmentMs(travel.index, next) });
    }, wait);
    return () => window.clearTimeout(timer);
  }, [travel, target]);
  return travel;
}

interface EnvelopeProps {
  journey: Journey;
  replay: boolean;
  onLanded: (bundleId: string) => void;
}

function Envelope({ journey, replay, onLanded }: EnvelopeProps) {
  const target = stageIndex(journey.stage);
  const travel = useTravel(target, journey.lastUpdateMs, replay);
  const shownStage = STAGES[travel.index] ?? "origin";
  const fraction = screenFraction(journey, shownStage);
  // O estado final só aparece quando o envelope lá chega, não a meio da viagem.
  const [settled, setSettled] = useState(travel.index === target && travel.durationMs === 0);
  useEffect(() => {
    if (travel.index !== target) {
      setSettled(false);
      return;
    }
    const timer = window.setTimeout(() => setSettled(true), travel.durationMs);
    return () => window.clearTimeout(timer);
  }, [travel, target]);
  const landed = settled && journey.stage === "destination";
  useEffect(() => {
    if (landed) onLanded(journey.bundleId);
  }, [landed, onLanded, journey.bundleId]);
  const state = !settled
    ? "moving"
    : journey.expired
      ? "expired"
      : journey.waiting
        ? "waiting"
        : journey.delivered
          ? "delivered"
          : "moving";
  return (
    <div
      className={`envelope envelope-${journey.from} is-${state}${journey.observed ? "" : " is-inferred"}`}
      style={{ "--fraction": fraction, "--travel-ms": `${travel.durationMs}ms` } as React.CSSProperties}
      title={`${journey.label} · ${journey.bundleId}${journey.observed ? "" : " (posição inferida localmente)"}`}
    >
      <span className="envelope-icon">
        <Icon name={state === "expired" ? "alert" : state === "delivered" ? "check" : "envelope"} size={16} />
      </span>
      <span className="envelope-label data">{journey.label}</span>
    </div>
  );
}
