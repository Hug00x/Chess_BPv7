import { useMemo, useState } from "react";
import type { Observation } from "../../api/types";
import { formatBytes } from "../../domain/format";
import { formatOffset, hexBytes, regionOf, rows } from "../../domain/hex";
import { bytesOf, downloadName, hopPhrase, isWire, observationPlace } from "../../domain/observations";
import { Icon } from "../Icon";

export function HexView({ bundleId, observation }: { bundleId: string; observation: Observation }) {
  const blocks = observation.decoded?.blocks ?? [];
  const bytes = useMemo(() => hexBytes(observation.hex, blocks), [observation.hex, blocks]);
  const [focusBlock, setFocusBlock] = useState<number | null>(null);
  const download = () => {
    const url = URL.createObjectURL(new Blob([bytesOf(observation)], { type: "application/cbor" }));
    const link = Object.assign(document.createElement("a"), { href: url, download: downloadName(bundleId, observation) });
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="hex-view">
      <div className="hex-head">
        {isWire(observation) ? (
          <p className="observation-note is-prose">
            {formatBytes(observation.size_bytes)} no fio, {hopPhrase(observation)}, enviados por{" "}
            <code className="data">{observation.node_eid || "?"}</code>. Bytes exatos de uma transferência TCPCLv4
            (XFER_SEGMENT), remontados a partir do tcpdump do satélite.
          </p>
        ) : (
          <p className="observation-note is-prose">
            {formatBytes(observation.size_bytes)} capturados {observationPlace(observation)} (nó{" "}
            <code className="data">{observation.node_eid}</code>). Bytes que o dtn7-rs serializa com{" "}
            <code className="data">to_cbor()</code>, não uma reconstrução da interface.
          </p>
        )}
        <button type="button" className="button button-quiet" onClick={download}>
          <Icon name="download" size={16} /> .cbor
        </button>
      </div>
      <ul className="hex-legend">
        <li className="region-framing">marcas do array (0x9f … 0xff)</li>
        {blocks.map((block, index) => (
          <li
            key={index}
            className={`region-${regionOf(block)}${focusBlock === index ? " is-focused" : ""}`}
            onMouseEnter={() => setFocusBlock(index)}
            onMouseLeave={() => setFocusBlock(null)}
          >
            {block.title} · {block.span.end - block.span.start} B
          </li>
        ))}
      </ul>
      <div className={`hex-dump data${focusBlock !== null ? " has-focus" : ""}`} role="table" aria-label="Bytes do bundle">
        {rows(bytes).map((row) => (
          <div className="hex-row" role="row" key={row[0]?.offset}>
            <span className="hex-offset" role="rowheader">{formatOffset(row[0]?.offset ?? 0)}</span>
            <span className="hex-bytes" role="cell">
              {row.map((byte) => (
                <span
                  key={byte.offset}
                  className={`hex-byte region-${byte.region}${byte.block !== null && byte.block === focusBlock ? " is-focused" : ""}`}
                >
                  {byte.hex}
                </span>
              ))}
            </span>
            <span className="hex-ascii" role="cell">
              {row.map((byte) => (
                <span key={byte.offset} className={`region-${byte.region}${byte.block !== null && byte.block === focusBlock ? " is-focused" : ""}`}>
                  {byte.ascii}
                </span>
              ))}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
