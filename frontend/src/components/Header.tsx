import type { SocketStatus } from "../api/socket";
import type { BpaStatus, NodeConfig } from "../api/types";
import { NODE_LABEL, nodeOfEid } from "../domain/labels";

export type View = "game" | "observatory";

interface HeaderProps {
  node: NodeConfig | null;
  bpa: BpaStatus | null;
  backend: SocketStatus;
  telemetry: SocketStatus;
  view: View;
  onView: (view: View) => void;
}

export function Header({ node, bpa, backend, telemetry, view, onView }: HeaderProps) {
  const nodeName = nodeOfEid(node?.local_eid) ?? "earth";
  const bpaOk = backend === "open" && bpa?.receiver_connected;
  return (
    <header className="app-header">
      <div className="brand">
        <h1>Xadrez interplanetário</h1>
        <span className="brand-sub">BPv7 · RFC 9171 · dtn7-rs</span>
      </div>
      <nav className="segmented" aria-label="Vistas">
        <button type="button" aria-pressed={view === "game"} onClick={() => onView("game")}>
          Partida
        </button>
        <button type="button" aria-pressed={view === "observatory"} onClick={() => onView("observatory")}>
          Observatório
        </button>
      </nav>
      <div className="header-status">
        <span className={`chip ${bpaOk ? "tone-open" : "tone-failure"}`} title={bpa?.last_error ?? undefined}>
          {backend !== "open" ? "backend desligado" : bpaOk ? "BPA local ligado" : "BPA local indisponível"}
        </span>
        <span
          className={`chip ${telemetry === "open" ? "tone-open" : telemetry === "disabled" ? "tone-neutral" : "tone-stored"}`}
        >
          {telemetry === "open" ? "telemetria" : telemetry === "disabled" ? "sem telemetria" : "telemetria a ligar"}
        </span>
        {node && (
          <span className={`node-badge node-${nodeName}`}>
            <strong>Nó {NODE_LABEL[nodeName]}</strong>
            <code className="data">{node.local_eid}</code>
          </span>
        )}
      </div>
    </header>
  );
}
