import { useState } from "react";
import { setContact } from "../../api/client";
import type { AppEvent, ContactPair, LabStoredBundle, NodeName } from "../../api/types";
import type { Telemetry } from "../../api/useTelemetry";
import { formatDuration, shortBundleId } from "../../domain/format";
import type { Endpoint, Journey } from "../../domain/journey";
import { CONSTRAINT_LABEL, NODE_LABEL } from "../../domain/labels";
import { Icon } from "../Icon";
import { EventLog } from "../network/EventLog";
import { type ContactView, Topology } from "../network/Topology";
import "./observatory.css";

const NODES: NodeName[] = ["earth", "relay", "moon"];
const LOG_LIMIT = 40;

interface ObservatoryProps {
  telemetryUrl: string | null;
  telemetry: Telemetry;
  journeys: Journey[];
  contacts: Record<ContactPair, ContactView>;
  appEvents: AppEvent[];
  localNode: Endpoint;
  nowMs: number;
}

export function Observatory({ telemetryUrl, telemetry, journeys, contacts, appEvents, localNode, nowMs }: ObservatoryProps) {
  const [busyPair, setBusyPair] = useState<ContactPair | null>(null);
  const [error, setError] = useState<string | null>(null);
  const snapshot = telemetry.snapshot;

  if (!telemetryUrl || !snapshot) {
    return (
      <section className="panel observatory">
        <div className="empty-state">
          <strong>{telemetryUrl ? "A telemetria do laboratório não responde" : "Telemetria desativada"}</strong>
          <span>
            O observatório lê os logs e os armazenamentos dos três BPAs a partir do host. Não transporta jogadas: sem ele, a
            partida continua a funcionar.
          </span>
          <code>uv run --project backend python -m dtn_chess.telemetry</code>
          {telemetryUrl && <span>À espera de {telemetryUrl}…</span>}
        </div>
      </section>
    );
  }

  const toggle = async (pair: ContactPair) => {
    const action = contacts[pair] === "open" ? "close" : "open";
    setBusyPair(pair);
    setError(null);
    try {
      await setContact(telemetryUrl, pair, action);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusyPair(null);
    }
  };

  return (
    <div className="observatory">
      <section className="panel observatory-topology" aria-label="Topologia e contactos">
        <header className="observatory-head">
          <div>
            <h2>Store-carry-forward em direto</h2>
            <p>
              Contactos emulados com iptables nos contentores; armazenamentos lidos de <code className="data">/status/store</code> de cada
              BPA; bytes de cada salto remontados do TCPCLv4 que o tcpdump do satélite vê. Só observação: as jogadas viajam apenas em
              bundles.
            </p>
          </div>
          <div className="observatory-status">
            <span className={`chip ${snapshot.capturing ? "tone-open" : "tone-failure"}`}>
              {snapshot.capturing ? "captura TCPCLv4 ativa" : "captura TCPCLv4 parada"}
            </span>
            {error && <p className="observatory-error">{error}</p>}
          </div>
        </header>
        <Topology
          journeys={journeys}
          contacts={contacts}
          relayCount={snapshot.nodes.relay?.store.length ?? null}
          localNode={localNode}
          size="large"
          renderLinkControl={
            snapshot.contact_control
              ? (pair) => (
                  <button
                    type="button"
                    className="button button-quiet link-toggle"
                    disabled={busyPair !== null}
                    onClick={() => void toggle(pair)}
                  >
                    <Icon name={contacts[pair] === "open" ? "unlink" : "link"} size={16} />
                    {busyPair === pair ? "a aplicar…" : contacts[pair] === "open" ? "Fechar contacto" : "Abrir contacto"}
                  </button>
                )
              : undefined
          }
        />
      </section>

      <div className="store-columns">
        {NODES.map((node) => (
          <section key={node} className={`panel store-panel node-${node}`} aria-label={`Armazenamento de ${NODE_LABEL[node]}`}>
            <header>
              <h3>{NODE_LABEL[node]}</h3>
              <span className={`chip ${snapshot.nodes[node]?.reachable ? "tone-open" : "tone-failure"}`}>
                {snapshot.nodes[node]?.reachable ? "BPA a responder" : "BPA inacessível"}
              </span>
            </header>
            <StoreList bundles={snapshot.nodes[node]?.store ?? []} nowMs={nowMs} />
          </section>
        ))}
      </div>

      <section className="panel observatory-log" aria-label="Eventos dos BPAs">
        <header>
          <h3 className="panel-title">Logs dos BPAs e da aplicação</h3>
        </header>
        <EventLog appEvents={appEvents} labEvents={telemetry.events} limit={LOG_LIMIT} verbose />
      </section>
    </div>
  );
}

function StoreList({ bundles, nowMs }: { bundles: LabStoredBundle[]; nowMs: number }) {
  if (bundles.length === 0) {
    return <p className="store-empty">Armazenamento vazio.</p>;
  }
  return (
    <ul className="store-list">
      {bundles.map((bundle) => {
        const lifetime = bundle.lifetime_ms ?? 0;
        const left = bundle.expires_ms ? bundle.expires_ms - nowMs : null;
        return (
          <li key={bundle.bundle_id}>
            <p className="store-title">
              <Icon name="envelope" size={15} /> {describe(bundle)}
            </p>
            <code className="data store-id" title={bundle.bundle_id}>
              {shortBundleId(bundle.bundle_id)}
            </code>
            <p className="store-meta">
              guardado há {formatDuration(nowMs - bundle.first_seen_ms)}
              {left !== null && ` · ${left > 0 ? `expira em ${formatDuration(left)}` : "lifetime esgotado"}`}
            </p>
            {left !== null && lifetime > 0 && (
              <div className="lifetime-bar" aria-hidden>
                <span style={{ transform: `scaleX(${Math.max(0, left) / lifetime})` }} />
              </div>
            )}
            <div className="store-constraints">
              {bundle.constraints.map((name) => (
                <span key={name} className="chip no-dot">
                  {CONSTRAINT_LABEL[name] ?? name}
                </span>
              ))}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function describe(bundle: LabStoredBundle): string {
  const message = bundle.message;
  if (message?.type === "move") return `Jogada ${message.move ?? ""} · seq ${message.seq ?? ""}`;
  if (message?.type === "ack") return `ACK · seq ${message.seq ?? 0}`;
  if (message?.type === "new_game") return "Pedido de nova partida";
  return "Bundle";
}
