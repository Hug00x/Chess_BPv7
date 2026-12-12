import type { Observation } from "../../api/types";
import { diagnosticLines } from "../../domain/cbor";
import { regionOf } from "../../domain/hex";

const INDENT = "  ";

export function CborView({ observation }: { observation: Observation }) {
  const decoded = observation.decoded;
  if (!decoded) return <p className="inspector-error">{observation.error}</p>;
  const lines = diagnosticLines(decoded.diagnostic, decoded.blocks);
  return (
    <div className="cbor-view">
      <p className="observation-note">
        Notação de diagnóstico CBOR (RFC 8949) dos bytes capturados. Cada bloco é um array; o bundle é um array indefinido.
      </p>
      <pre className="cbor-code data" aria-label="CBOR descodificado">
        {lines.map((line, index) => {
          const block = line.block !== undefined ? decoded.blocks[line.block] : undefined;
          return (
            <span key={index} className={`cbor-line${block ? ` region-${regionOf(block)}` : ""}`}>
              <span className="cbor-code-text">{INDENT.repeat(line.indent) + line.code}</span>
              {line.comment && <span className="cbor-comment">; {line.comment}</span>}
            </span>
          );
        })}
      </pre>
    </div>
  );
}
