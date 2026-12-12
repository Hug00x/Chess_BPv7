import type { BundleHistoryEntry, Move } from "../../api/types";
import { formatBytes, formatClock, shortBundleId } from "../../domain/format";
import { DECISION_LABEL, MESSAGE_KIND_LABEL, TRANSMISSION_REASON_LABEL } from "../../domain/labels";

interface HistoryViewProps {
  history: BundleHistoryEntry[];
  moves: Move[];
  selected: string | null;
  onSelect: (bundleId: string) => void;
}

export function HistoryView({ history, moves, selected, onSelect }: HistoryViewProps) {
  if (history.length === 0) {
    return (
      <div className="empty-state">
        <strong>Ainda sem bundles nesta partida</strong>
        <span>Cada jogada, ACK e pedido de partida aparece aqui com o ID BPv7 real.</span>
      </div>
    );
  }
  const sanBySeq = new Map(moves.map((move) => [move.seq, move.san]));
  return (
    <div className="history-view">
      <table>
        <thead>
          <tr>
            <th scope="col">Hora</th>
            <th scope="col">Sentido</th>
            <th scope="col">Mensagem</th>
            <th scope="col">Bundle</th>
            <th scope="col">Resultado</th>
            <th scope="col" className="numeric">Payload</th>
          </tr>
        </thead>
        <tbody>
          {[...history].reverse().map((entry) => {
            const seq = entry.seq ?? seqOf(entry.message_key);
            const san = seq !== null ? sanBySeq.get(seq) : undefined;
            const kind = MESSAGE_KIND_LABEL[entry.kind ?? ""] ?? entry.kind ?? "—";
            const outcome =
              entry.direction === "out"
                ? `${TRANSMISSION_REASON_LABEL[entry.reason ?? ""] ?? entry.reason ?? ""}${entry.attempt && entry.attempt > 1 ? ` · tentativa ${entry.attempt}` : ""}`
                : (DECISION_LABEL[entry.decision ?? ""] ?? entry.decision ?? "");
            return (
              <tr
                key={`${entry.direction}-${entry.bundle_id}`}
                className={entry.bundle_id === selected ? "is-selected" : undefined}
              >
                <td className="data">{formatClock(entry.ts_ms)}</td>
                <td>
                  <span className={`direction direction-${entry.direction}`}>
                    {entry.direction === "out" ? "enviado" : "recebido"}
                  </span>
                </td>
                <td>
                  {kind}
                  {seq ? ` · seq ${seq}` : ""}
                  {san && entry.kind === "move" ? ` · ${san}` : ""}
                </td>
                <td>
                  <button type="button" className="link-button data" onClick={() => onSelect(entry.bundle_id)}>
                    {shortBundleId(entry.bundle_id)}
                  </button>
                </td>
                <td className={entry.decision === "rejected" ? "is-rejected" : undefined}>{outcome}</td>
                <td className="numeric data">{formatBytes(entry.payload_bytes)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function seqOf(messageKey: string | null): number | null {
  const seq = Number(messageKey?.split(":").at(-1));
  return Number.isInteger(seq) && seq > 0 ? seq : null;
}
