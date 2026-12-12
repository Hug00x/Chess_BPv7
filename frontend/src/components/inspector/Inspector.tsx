import { useEffect, useId, useMemo, useState } from "react";
import { api, wireObservations } from "../../api/client";
import type { BundleHistoryEntry, Inspection, Move, NodeName, Observation } from "../../api/types";
import { shortBundleId } from "../../domain/format";
import { localTitle, orderObservations, preferredObservation, previousHop } from "../../domain/observations";
import { Route } from "../Route";
import { BlocksView } from "./BlocksView";
import { CborView } from "./CborView";
import { HexView } from "./HexView";
import { HistoryView } from "./HistoryView";
import "./inspector.css";

const TABS = [
  { id: "blocks", label: "Blocos BPv7" },
  { id: "cbor", label: "CBOR descodificado" },
  { id: "hex", label: "Hexadecimal" },
  { id: "history", label: "Histórico" },
] as const;

type TabId = (typeof TABS)[number]["id"];

interface InspectorProps {
  bundleId: string | null;
  following: boolean;
  onFollow: () => void;
  onSelect: (bundleId: string) => void;
  history: BundleHistoryEntry[];
  moves: Move[];
  localNode: NodeName;
  /** Telemetria do laboratório: acrescenta os bytes de cada salto no fio. */
  telemetryUrl: string | null;
  /** Muda quando há eventos novos; volta a pedir as observações (ex.: salto seguinte). */
  revision: string;
}

interface Sources {
  bundleId: string;
  local: Inspection | null;
  wire: Observation[];
}

export function Inspector(props: InspectorProps) {
  const { bundleId, following, onFollow, onSelect, history, moves, localNode, telemetryUrl, revision } = props;
  const [tab, setTab] = useState<TabId>("blocks");
  const [sources, setSources] = useState<Sources | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosenPoint, setChosenPoint] = useState<string | null>(null);
  const tabsId = useId();

  useEffect(() => setChosenPoint(null), [bundleId]);

  useEffect(() => {
    if (!bundleId) {
      setSources(null);
      return;
    }
    let cancelled = false;
    const wire = telemetryUrl
      ? wireObservations(telemetryUrl, bundleId)
          .then((result) => result.observations)
          .catch(() => [] as Observation[])
      : Promise.resolve([] as Observation[]);
    Promise.all([api.inspect(bundleId), wire])
      .then(([local, hops]) => {
        if (cancelled) return;
        setSources({ bundleId, local, wire: hops });
        setError(null);
      })
      .catch((failure: Error) => {
        if (!cancelled) setError(failure.message);
      });
    return () => {
      cancelled = true;
    };
  }, [bundleId, telemetryUrl, revision]);

  const observations = useMemo(
    () =>
      sources && sources.bundleId === bundleId
        ? orderObservations([...(sources.local?.observations ?? []), ...sources.wire])
        : [],
    [sources, bundleId],
  );
  const observation =
    observations.find((item) => item.observation_point === chosenPoint) ??
    preferredObservation(observations, localNode);
  const entry = history.find((item) => item.bundle_id === bundleId);

  return (
    <section className="panel inspector" aria-label="Inspetor de protocolo">
      <header className="inspector-head">
        <div className="segmented" role="tablist" aria-label="Vistas do bundle">
          {TABS.map((item) => (
            <button
              key={item.id}
              id={`${tabsId}-${item.id}`}
              type="button"
              role="tab"
              aria-selected={tab === item.id}
              aria-controls={`${tabsId}-panel`}
              onClick={() => setTab(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>
        {bundleId && (
          <div className="inspector-target">
            {entry && <span className={`direction direction-${entry.direction}`}>{entry.direction === "out" ? "enviado" : "recebido"}</span>}
            <code className="data" title={bundleId}>{shortBundleId(bundleId)}</code>
            {following ? (
              <span className="chip tone-open">a seguir o mais recente</span>
            ) : (
              <button type="button" className="link-button" onClick={onFollow}>
                seguir o mais recente
              </button>
            )}
          </div>
        )}
      </header>
      {tab !== "history" && observations.length > 1 && observation && (
        <div className="observation-picker">
          <span className="observation-picker-label">Bytes vistos em</span>
          <div className="segmented segmented-small" role="radiogroup" aria-label="Ponto de observação dos bytes">
            {observations.map((item) => (
              <button
                key={item.observation_point}
                type="button"
                role="radio"
                aria-checked={item === observation}
                className={item.link ? "is-wire" : undefined}
                onClick={() => setChosenPoint(item.observation_point)}
              >
                {item.link ? <Route from={item.link.from} to={item.link.to} /> : localTitle(item)}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="inspector-body" role="tabpanel" id={`${tabsId}-panel`} aria-labelledby={`${tabsId}-${tab}`}>
        {tab === "history" ? (
          <HistoryView history={history} moves={moves} selected={bundleId} onSelect={(id) => { onSelect(id); setTab("blocks"); }} />
        ) : !bundleId ? (
          <div className="empty-state">
            <strong>Nenhum bundle ainda</strong>
            <span>Jogue ou comece uma partida: o bundle real gerado pelo BPA aparece aqui, bloco a bloco.</span>
          </div>
        ) : error ? (
          <p className="inspector-error">Falha ao obter o bundle: {error}</p>
        ) : !observation ? (
          <div className="empty-state">
            <strong>Ainda sem bytes deste bundle</strong>
            <span>
              {telemetryUrl
                ? "Aparecem quando o bundle atravessar uma ligação (captura TCPCLv4 no satélite) ou chegar ao BPA local."
                : "Sem a telemetria do laboratório só há os bytes que o BPA local ainda tinha guardados; este já tinha seguido."}
            </span>
          </div>
        ) : tab === "blocks" ? (
          <BlocksView observation={observation} previous={previousHop(observations, observation)} />
        ) : tab === "cbor" ? (
          <CborView observation={observation} />
        ) : (
          <HexView bundleId={bundleId} observation={observation} />
        )}
      </div>
    </section>
  );
}
