/**
 * Notação de diagnóstico CBOR (RFC 8949 §8) anotada, a partir da estrutura que o
 * descodificador do backend devolve (byte strings chegam como {bstr, length}).
 */

import type { DecodedBlock } from "../api/types";

export interface CborLine {
  indent: number;
  code: string;
  comment?: string;
  /** Índice do bloco a que a linha pertence (para a cor). */
  block?: number;
}

const BSTR_PREVIEW_HEX_CHARS = 24;
const DTN_URI_SCHEME = 1;
const PRIMARY_LABELS = [
  "versão do protocolo",
  "flags de controlo do bundle",
  "tipo de CRC",
  "EID de destino",
  "EID de origem",
  "EID report-to",
  "timestamp de criação [ms DTN, sequência]",
  "lifetime (ms)",
];
const FRAGMENT_LABELS = ["offset do fragmento", "comprimento total da ADU"];
const CANONICAL_LABELS = [
  "tipo de bloco",
  "número do bloco",
  "flags de controlo do bloco",
  "tipo de CRC",
  "dados do bloco (byte string)",
];

interface ByteString {
  bstr: string;
  length: number;
}

function isByteString(value: unknown): value is ByteString {
  return typeof value === "object" && value !== null && "bstr" in value && "length" in value;
}

export function renderValue(value: unknown): string {
  if (isByteString(value)) {
    const preview = value.bstr.slice(0, BSTR_PREVIEW_HEX_CHARS);
    const truncated = value.bstr.length > BSTR_PREVIEW_HEX_CHARS;
    return truncated ? `h'${preview}…' (${value.length} bytes)` : `h'${value.bstr}'`;
  }
  if (Array.isArray(value)) return `[${value.map(renderValue).join(", ")}]`;
  if (typeof value === "string") return JSON.stringify(value);
  return String(value);
}

/** Comentário extra para EIDs no formato [1, "//nó/serviço"]. */
function eidComment(value: unknown): string | undefined {
  if (Array.isArray(value) && value[0] === DTN_URI_SCHEME && typeof value[1] === "string") {
    return `dtn:${value[1]}`;
  }
  return undefined;
}

function labelsFor(block: DecodedBlock | undefined, items: unknown[]): string[] {
  if (block?.kind === "primary") {
    const isFragment = block.flags.includes("is_fragment");
    const labels = [...PRIMARY_LABELS, ...(isFragment ? FRAGMENT_LABELS : [])];
    return items.length > labels.length ? [...labels, "CRC"] : labels;
  }
  return items.length > CANONICAL_LABELS.length ? [...CANONICAL_LABELS, "CRC"] : CANONICAL_LABELS;
}

export function diagnosticLines(diagnostic: unknown, blocks: DecodedBlock[]): CborLine[] {
  if (!Array.isArray(diagnostic)) return [{ indent: 0, code: renderValue(diagnostic) }];
  const lines: CborLine[] = [
    { indent: 0, code: "[_", comment: "bundle: array CBOR de comprimento indefinido (0x9f)" },
  ];
  diagnostic.forEach((blockValue, index) => {
    const block = blocks[index];
    const last = index === diagnostic.length - 1;
    if (!Array.isArray(blockValue)) {
      lines.push({ indent: 1, code: renderValue(blockValue), block: index });
      return;
    }
    lines.push({ indent: 1, code: "[", comment: block?.title, block: index });
    const labels = labelsFor(block, blockValue);
    blockValue.forEach((item, position) => {
      const separator = position < blockValue.length - 1 ? "," : "";
      const label = labels[position];
      const eid = eidComment(item);
      lines.push({
        indent: 2,
        code: `${renderValue(item)}${separator}`,
        comment: eid ? `${label ?? ""} = ${eid}` : label,
        block: index,
      });
    });
    lines.push({ indent: 1, code: last ? "]" : "],", block: index });
  });
  lines.push({ indent: 0, code: "]", comment: "fim do array indefinido (0xff)" });
  return lines;
}
