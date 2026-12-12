import { useEffect, useState } from "react";
import type { ContactPair, ContactState } from "../../api/types";
import { type Endpoint, type Journey, STAGES, screenFraction, stageIndex } from "../../domain/journey";
import { Icon } from "../Icon";
import "./network.css";

/** Tempo mínimo em cada etapa: no laboratório um salto dura ~40 ms, invisível a olho. */
const STAGE_DWELL_MS = 420;
/** Um percurso que já mudou de etapa há mais do que isto aparece logo na etapa atual. */
const REPLAY_WINDOW_MS = STAGE_DWELL_MS * STAGES.length;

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
        {journeys.map((journey) => (
          <Envelope key={journey.bundleId} journey={journey} />
        ))}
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

/** Avança uma etapa de cada vez, com uma pausa mínima entre etapas. */
/**
 * Etapa mostrada: avança uma etapa de cada vez (cada uma fica visível pelo menos
 * STAGE_DWELL_MS), para que um salto rápido no laboratório (milissegundos) se
 * veja. Ao abrir a página, um bundle que já está parado há algum tempo (ex.:
 * guardado no satélite) aparece logo onde está, sem repetir o percurso.
 */
function useSteppedStage(target: number, lastUpdateMs: number): number {
  const [shown, setShown] = useState(() => (Date.now() - lastUpdateMs > REPLAY_WINDOW_MS ? target : 0));
  useEffect(() => {
    if (shown >= target) {
      if (shown > target) setShown(target);
      return;
    }
    const timer = window.setTimeout(() => setShown((value) => value + 1), shown === 0 ? STAGE_DWELL_MS / 2 : STAGE_DWELL_MS);
    return () => window.clearTimeout(timer);
  }, [shown, target]);
  return shown;
}

function Envelope({ journey }: { journey: Journey }) {
  const shownIndex = useSteppedStage(stageIndex(journey.stage), journey.lastUpdateMs);
  const shownStage = STAGES[shownIndex] ?? "origin";
  const arrived = shownIndex === stageIndex(journey.stage);
  const fraction = screenFraction(journey, shownStage);
  const state = journey.expired && arrived
    ? "expired"
    : journey.waiting && arrived
      ? "waiting"
      : journey.delivered && arrived
        ? "delivered"
        : "moving";
  return (
    <div
      className={`envelope envelope-${journey.from} is-${state}${journey.observed ? "" : " is-inferred"}`}
      style={{ "--fraction": fraction } as React.CSSProperties}
      title={`${journey.label} · ${journey.bundleId}${journey.observed ? "" : " (posição inferida localmente)"}`}
    >
      <span className="envelope-icon">
        <Icon name={state === "expired" ? "alert" : state === "delivered" ? "check" : "envelope"} size={16} />
      </span>
      <span className="envelope-label data">{journey.label}</span>
    </div>
  );
}
