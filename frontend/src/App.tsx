import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api/client";
import type { BundleHistoryEntry, ContactPair } from "./api/types";
import { useGameLive } from "./api/useGameLive";
import { useTelemetry } from "./api/useTelemetry";
import { Board, type LastMove } from "./components/board/Board";
import { GamePanel } from "./components/game/GamePanel";
import { Header, type View } from "./components/Header";
import { Inspector } from "./components/inspector/Inspector";
import { EventLog } from "./components/network/EventLog";
import { type ContactView, Topology } from "./components/network/Topology";
import { Observatory } from "./components/observatory/Observatory";
import { uciFrom, uciTo } from "./domain/board";
import { deriveJourneys, type Endpoint } from "./domain/journey";
import { useHashView, useServerNow } from "./hooks";

/** Um percurso terminado (entregue ou expirado) fica visível este tempo. */
const FINISHED_JOURNEY_RETAIN_MS = 2_600;
const HISTORY_REFRESH_DELAY_MS = 120;
const HISTORY_EVENTS = new Set(["bundle_submitted", "bundle_delivered", "message_rejected", "duplicate_detected"]);
const VIEWS: Record<string, View> = { "#/partida": "game", "#/observatorio": "observatory" };
const UNOBSERVED: Record<ContactPair, ContactView> = { "earth-sat": "unobserved", "sat-moon": "unobserved" };

export function App() {
  const { state, events, status } = useGameLive();
  const telemetry = useTelemetry(state?.node.telemetry_url ?? null);
  const nowMs = useServerNow(state?.server_time_ms);
  const [view, setView] = useHashView(VIEWS, "game");
  const [history, setHistory] = useState<BundleHistoryEntry[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [following, setFollowing] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const localNode: Endpoint = state?.node.node_name === "moon" ? "moon" : "earth";
  const gameId = state?.game?.game_id ?? null;

  // Histórico de bundles: volta a pedir quando chegam eventos que o alteram.
  const lastHistoryEvent = useMemo(
    () => events.filter((event) => HISTORY_EVENTS.has(event.kind)).at(-1)?.event_id ?? 0,
    [events],
  );
  useEffect(() => {
    const timer = window.setTimeout(() => {
      api.bundles().then(setHistory).catch(() => undefined);
    }, HISTORY_REFRESH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [lastHistoryEvent, gameId]);

  useEffect(() => {
    if (following) setSelected(history.at(-1)?.bundle_id ?? null);
  }, [following, history]);

  const selectBundle = useCallback((bundleId: string) => {
    setFollowing(false);
    setSelected(bundleId);
  }, []);

  const contacts = useMemo<Record<ContactPair, ContactView>>(() => {
    const observed = telemetry.snapshot?.contacts;
    if (!observed) return UNOBSERVED;
    return { "earth-sat": observed["earth-sat"] ?? "unobserved", "sat-moon": observed["sat-moon"] ?? "unobserved" };
  }, [telemetry.snapshot]);

  const journeys = useMemo(
    () =>
      deriveJourneys({
        localNode,
        gameId,
        appEvents: events,
        labEvents: telemetry.events,
        lab: telemetry.snapshot,
        moves: state?.moves ?? [],
        nowMs,
        retainMs: FINISHED_JOURNEY_RETAIN_MS,
      }),
    [localNode, gameId, events, telemetry.events, telemetry.snapshot, state?.moves, nowMs],
  );

  const run = useCallback(async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);

  const lastMove = useLastMove(state?.moves);
  // O inspetor volta a pedir os bytes quando há eventos locais ou um salto novo no fio.
  const wireHops = useMemo(
    () => telemetry.events.filter((event) => event.kind === "on_wire" && event.bundle_id === selected).length,
    [telemetry.events, selected],
  );
  const inspectorRevision = `${events.at(-1)?.event_id ?? 0}:${wireHops}`;

  return (
    <div className="app">
      <Header
        node={state?.node ?? null}
        bpa={state?.bpa ?? null}
        backend={status}
        telemetry={telemetry.status}
        view={view}
        onView={setView}
      />
      {error && (
        <div className="error-banner" role="alert">
          <span>{error}</span>
          <button type="button" className="link-button" onClick={() => setError(null)}>
            fechar
          </button>
        </div>
      )}
      {!state ? (
        <main className="loading">A ligar ao backend local…</main>
      ) : view === "observatory" ? (
        <main className="observatory-layout">
          <Observatory
            telemetryUrl={state.node.telemetry_url}
            telemetry={telemetry}
            journeys={journeys}
            contacts={contacts}
            appEvents={events}
            localNode={localNode}
            nowMs={nowMs}
          />
        </main>
      ) : (
        <main className="game-layout">
          <section className="panel board-column" aria-label="Tabuleiro">
            <Board
              fen={state.game?.fen ?? INITIAL_FEN}
              orientation={state.node.color}
              legalMoves={busy ? [] : (state.game?.legal_moves ?? [])}
              lastMove={lastMove}
              lastMovePending={state.moves.at(-1)?.delivery_state === "awaiting_ack"}
              checkSquare={state.game?.check_square ?? null}
              onMove={(uci) => void run(() => api.play(uci))}
            />
            <GamePanel
              state={state}
              nowMs={nowMs}
              busy={busy}
              onNewGame={() => void run(() => api.newGame())}
              onResend={(key) => void run(() => api.resend(key))}
              onLifetime={(ms) => void run(() => api.setLifetime(ms))}
              onInspect={selectBundle}
            />
          </section>
          <div className="side-column">
            <Inspector
              bundleId={selected}
              following={following}
              onFollow={() => setFollowing(true)}
              onSelect={selectBundle}
              history={history}
              moves={state.moves}
              localNode={localNode}
              telemetryUrl={telemetry.status === "open" ? state.node.telemetry_url : null}
              revision={inspectorRevision}
            />
            <section className="panel live-panel" aria-label="Rede em direto e registo de eventos">
              <h2 className="panel-title">Rede em direto / registo de eventos</h2>
              <Topology
                journeys={journeys}
                contacts={contacts}
                relayCount={telemetry.snapshot ? (telemetry.snapshot.nodes.relay?.store.length ?? 0) : null}
                localNode={localNode}
              />
              <EventLog appEvents={events} labEvents={telemetry.events} />
            </section>
          </div>
        </main>
      )}
    </div>
  );
}

const INITIAL_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

function useLastMove(moves: { seq: number; uci: string; san: string }[] | undefined): LastMove | null {
  const last = moves?.at(-1);
  const cached = useRef<LastMove | null>(null);
  if (!last) return null;
  if (cached.current?.seq !== last.seq || cached.current.uci !== last.uci) {
    cached.current = { seq: last.seq, uci: last.uci, san: last.san, from: uciFrom(last.uci), to: uciTo(last.uci) };
  }
  return cached.current;
}
