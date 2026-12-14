import { useEffect, useRef, useState } from "react";
import type { GameState, Move, Pending } from "../../api/types";
import { formatDuration, shortBundleId } from "../../domain/format";
import { Icon } from "../Icon";
import { describeStatus } from "./status";
import "./game.css";

const LIFETIME_CHOICES_MS = [10_000, 30_000, 60_000, 300_000, 900_000];
const CONFIRM_WINDOW_MS = 4_000;

interface GamePanelProps {
  state: GameState;
  nowMs: number;
  busy: boolean;
  onNewGame: () => void;
  onResend: (messageKey: string) => void;
  onLifetime: (lifetimeMs: number) => void;
  onInspect: (bundleId: string) => void;
}

export function GamePanel({
  state,
  nowMs,
  busy,
  onNewGame,
  onResend,
  onLifetime,
  onInspect,
}: GamePanelProps) {
  const status = describeStatus(state, nowMs);
  return (
    <section className="game-panel" aria-label="Estado da partida">
      <div className={`status-line tone-${status.tone}`} role="status" aria-live="polite">
        <span className="status-dot" aria-hidden />
        <div>
          <p className="status-title">{status.title}</p>
          <p className="status-detail">{status.detail}</p>
        </div>
      </div>

      {state.pending.map((pending) => (
        <PendingCard
          key={pending.message_key}
          pending={pending}
          nowMs={nowMs}
          busy={busy}
          onResend={onResend}
          onInspect={onInspect}
        />
      ))}

      <MoveList moves={state.moves} gameId={state.game?.game_id ?? null} />

      <div className="game-actions">
        <NewGameButton
          busy={busy}
          gameInProgress={state.game?.status === "active" || state.game?.status === "awaiting_peer"}
          onConfirm={onNewGame}
        />
        <fieldset className="lifetime" disabled={busy}>
          <legend>Lifetime dos próximos bundles</legend>
          <div className="segmented">
            {LIFETIME_CHOICES_MS.map((choice) => (
              <button
                key={choice}
                type="button"
                aria-pressed={state.settings.bundle_lifetime_ms === choice}
                onClick={() => onLifetime(choice)}
              >
                {formatDuration(choice)}
              </button>
            ))}
          </div>
        </fieldset>
      </div>
    </section>
  );
}

function PendingCard({
  pending,
  nowMs,
  busy,
  onResend,
  onInspect,
}: {
  pending: Pending;
  nowMs: number;
  busy: boolean;
  onResend: (messageKey: string) => void;
  onInspect: (bundleId: string) => void;
}) {
  const latest = pending.transmissions.at(-1);
  const total = latest ? latest.lifetime_ms : 1;
  const left = latest ? Math.max(0, latest.expires_ms - nowMs) : 0;
  const failing = pending.ack_timed_out || pending.all_lifetimes_elapsed;
  const title =
    pending.kind === "new_game" ? "Pedido de nova partida" : `${pending.san ?? pending.uci} · seq ${pending.seq}`;
  return (
    <div className={`pending-card${failing ? " is-failing" : ""}`}>
      <div className="pending-head">
        <p className="pending-title">
          <Icon name="envelope" size={16} /> {title}
        </p>
        <button type="button" className="button button-quiet" disabled={busy} onClick={() => onResend(pending.message_key)}>
          <Icon name="resend" size={16} /> Reenviar
        </button>
      </div>
      {latest && (
        <div
          className="lifetime-bar"
          role="meter"
          aria-label="Lifetime restante do último bundle"
          aria-valuemin={0}
          aria-valuemax={total}
          aria-valuenow={left}
        >
          <span style={{ transform: `scaleX(${left / total})` }} />
        </div>
      )}
      <ul className="pending-attempts">
        {pending.transmissions.map((item) => (
          <li key={item.bundle_id}>
            <button type="button" className="link-button data" onClick={() => onInspect(item.bundle_id)}>
              {shortBundleId(item.bundle_id)}
            </button>
            <span>
              tentativa {item.attempt} · {item.lifetime_elapsed ? "lifetime esgotado" : `expira em ${formatDuration(item.expires_ms - nowMs)}`}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function MoveList({ moves, gameId }: { moves: Move[]; gameId: string | null }) {
  const listRef = useRef<HTMLOListElement>(null);
  useEffect(() => {
    listRef.current?.scrollTo({ left: listRef.current.scrollWidth, behavior: "smooth" });
  }, [moves.length]);
  if (!gameId) return null;
  const rows: [Move, Move | undefined][] = [];
  for (let index = 0; index < moves.length; index += 2) {
    rows.push([moves[index]!, moves[index + 1]]);
  }
  return (
    <div className="move-list">
      <p className="move-list-head">
        <span>Partida</span> <code className="data">{gameId}</code>
      </p>
      {moves.length === 0 ? (
        <p className="move-list-empty">Ainda sem jogadas. As brancas (Terra) começam.</p>
      ) : (
        <ol ref={listRef}>
          {rows.map(([white, black], index) => (
            <li key={white.seq}>
              <span className="move-number">{index + 1}.</span>
              <MoveChip move={white} last={!black && white.seq === moves.length} />
              {black && <MoveChip move={black} last={black.seq === moves.length} />}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function MoveChip({ move, last }: { move: Move; last: boolean }) {
  const pending = move.delivery_state === "awaiting_ack";
  const title = move.origin === "local"
    ? pending
      ? "Jogada local à espera de ACK"
      : move.delivery_state === "implicitly_acked"
        ? "Confirmada implicitamente pela jogada seguinte"
        : "Confirmada por ACK"
    : `Recebida no bundle ${move.applied_from_bundle ?? ""}`;
  return (
    <span className={`move-chip${last ? " is-last" : ""}${pending ? " is-pending" : ""}`} title={title}>
      {move.san}
    </span>
  );
}

function NewGameButton({ busy, gameInProgress, onConfirm }: { busy: boolean; gameInProgress: boolean; onConfirm: () => void }) {
  const [confirming, setConfirming] = useState(false);
  useEffect(() => {
    if (!confirming) return;
    const timer = window.setTimeout(() => setConfirming(false), CONFIRM_WINDOW_MS);
    return () => window.clearTimeout(timer);
  }, [confirming]);
  const handle = () => {
    if (gameInProgress && !confirming) {
      setConfirming(true);
      return;
    }
    setConfirming(false);
    onConfirm();
  };
  return (
    <button type="button" className={`button ${confirming ? "button-warning" : "button-primary"}`} disabled={busy} onClick={handle}>
      <Icon name="plus" size={16} />
      {confirming ? "Substituir a partida atual?" : "Nova partida"}
    </button>
  );
}
