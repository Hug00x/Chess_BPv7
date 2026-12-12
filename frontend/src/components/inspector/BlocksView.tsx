import type { DecodedBlock, DecodedField, Observation } from "../../api/types";
import { formatBytes, formatDuration } from "../../domain/format";
import { regionOf } from "../../domain/hex";
import { blockKey, changedBlocks, hopPhrase, observationPlace } from "../../domain/observations";
import { Icon } from "../Icon";

const HOP_COUNT_BLOCK_TYPE = 10;

const FIELD_LABEL: Record<string, string> = {
  version: "Versão",
  bundle_control_flags: "Flags",
  crc_type: "Tipo de CRC",
  destination: "Destino",
  source: "Origem",
  report_to: "Report-to",
  creation_timestamp: "Criação",
  lifetime_ms: "Lifetime",
  fragment_offset: "Offset do fragmento",
  total_adu_length: "ADU total",
  block_type: "Tipo de bloco",
  block_number: "Número do bloco",
  block_control_flags: "Flags do bloco",
  previous_node: "Nó anterior",
  hop_limit: "Limite de saltos",
  hop_count: "Saltos feitos",
  bundle_age_ms: "Idade do bundle",
  data_length: "Dados",
};

/** Campos mostrados à parte (CRC no rodapé do cartão, dados como mensagem). */
const HIDDEN_FIELDS = new Set(["crc_type", "data_utf8", "data_hex"]);

interface BlocksViewProps {
  observation: Observation;
  /** Salto anterior no fio, para assinalar os blocos que este BPA reescreveu. */
  previous?: Observation;
}

export function BlocksView({ observation, previous }: BlocksViewProps) {
  const decoded = observation.decoded;
  if (!decoded) {
    return <p className="inspector-error">Não foi possível descodificar: {observation.error}</p>;
  }
  const hasHopCount = decoded.blocks.some((block) => block.block_type === HOP_COUNT_BLOCK_TYPE);
  const changed = changedBlocks(observation, previous);
  const changedTitles = decoded.blocks.filter((block) => changed.has(blockKey(block))).map((block) => block.title);
  return (
    <div className="blocks-view">
      <p className="observation-note">
        <span className={`chip ${decoded.all_crcs_verified ? "tone-open" : "tone-failure"}`}>
          {decoded.all_crcs_verified ? "CRC verificados" : "CRC inválido"}
        </span>
        <span>
          {formatBytes(decoded.size_bytes)} capturados {observationPlace(observation)}
        </span>
      </p>
      {previous && (
        <p className="observation-note is-prose hop-diff">
          Face ao {hopPhrase(previous)}:{" "}
          {changedTitles.length === 0
            ? "bytes idênticos."
            : `${changedTitles.join(", ")} reescrito pelo nó que reencaminhou; o resto é igual byte a byte.`}
        </p>
      )}
      <div className="block-grid">
        {decoded.blocks.map((block) => (
          <BlockCard key={blockKey(block)} block={block} rewritten={changed.has(blockKey(block))} />
        ))}
        {!hasHopCount && (
          <article className="block-card region-extension is-absent">
            <header>
              <h3>Hop Count</h3>
              <span className="block-meta">tipo 10 · opcional</span>
            </header>
            <p className="block-absent-note">
              Ausente neste bundle: o dtn7-rs não acrescenta este bloco por omissão. Não é simulado.
            </p>
          </article>
        )}
      </div>
    </div>
  );
}

function BlockCard({ block, rewritten }: { block: DecodedBlock; rewritten: boolean }) {
  const region = regionOf(block);
  const data = block.fields.find((field) => field.name === "data_utf8");
  return (
    <article className={`block-card region-${region}${rewritten ? " is-rewritten" : ""}`}>
      <header>
        <h3>
          {block.title}
          {rewritten && <span className="chip tone-stored">reescrito neste salto</span>}
        </h3>
        <span className="block-meta">
          {block.kind === "primary" ? "bloco primário" : `tipo ${block.block_type} · bloco nº ${block.block_number}`}
          {" · "}bytes {block.span.start}–{block.span.end - 1}
        </span>
      </header>
      <dl className="field-list">
        {block.fields
          .filter((field) => !HIDDEN_FIELDS.has(field.name))
          .map((field) => (
            <FieldRow key={field.name} field={field} />
          ))}
      </dl>
      {data && <PayloadMessage text={String(data.value)} />}
      <footer className="crc-row">
        {block.crc.value_hex ? (
          <>
            <span>{block.crc.label}</span>
            <code className="data">{block.crc.value_hex}</code>
            <span className={block.crc.verified ? "crc-ok" : "crc-bad"}>
              <Icon name={block.crc.verified ? "check" : "alert"} size={14} />
              {block.crc.verified ? "recalculado e igual" : `esperado ${block.crc.computed_hex}`}
            </span>
          </>
        ) : (
          <span>Sem CRC neste bloco</span>
        )}
      </footer>
    </article>
  );
}

function FieldRow({ field }: { field: DecodedField }) {
  const label = FIELD_LABEL[field.name] ?? field.name;
  const display =
    field.name === "lifetime_ms" && typeof field.value === "number"
      ? `${field.value.toLocaleString("pt-PT")} ms (${formatDuration(field.value)})`
      : field.display;
  return (
    <>
      <dt>{label}</dt>
      <dd className="data">{display}</dd>
    </>
  );
}

const MESSAGE_FIELDS = ["type", "seq", "move", "player", "subject", "fen_after", "fen_applied"];

function PayloadMessage({ text }: { text: string }) {
  let document: Record<string, unknown> | null = null;
  try {
    const parsed: unknown = JSON.parse(text);
    if (parsed && typeof parsed === "object") document = parsed as Record<string, unknown>;
  } catch {
    document = null;
  }
  return (
    <div className="payload-message">
      <p className="payload-caption">Mensagem da aplicação (JSON UTF-8, opaca para o BPv7)</p>
      {document ? (
        <dl className="field-list">
          {MESSAGE_FIELDS.filter((name) => name in document).map((name) => (
            <FieldRow key={name} field={{ name, value: document[name], display: String(document[name]) }} />
          ))}
        </dl>
      ) : null}
      <details>
        <summary>JSON completo</summary>
        <pre className="data">{document ? JSON.stringify(document, null, 2) : text}</pre>
      </details>
    </div>
  );
}
