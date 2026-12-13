/** Linhas da vista hexadecimal, com cada byte associado ao bloco BPv7 a que pertence. */

import type { DecodedBlock } from "../api/types";

export type ByteRegion = "framing" | "primary" | "extension" | "payload";

export interface HexByte {
  offset: number;
  hex: string;
  ascii: string;
  region: ByteRegion;
  block: number | null;
}

export const BYTES_PER_ROW = 16;
const PAYLOAD_BLOCK_TYPE = 1;
const PRINTABLE_FIRST = 0x20;
const PRINTABLE_LAST = 0x7e;
const HEX_PAIR = 2;

export function regionOf(block: DecodedBlock): ByteRegion {
  if (block.kind === "primary") return "primary";
  return block.block_type === PAYLOAD_BLOCK_TYPE ? "payload" : "extension";
}

export function hexBytes(hex: string, blocks: DecodedBlock[]): HexByte[] {
  const bytes: HexByte[] = [];
  for (let index = 0; index * HEX_PAIR < hex.length; index += 1) {
    const pair = hex.slice(index * HEX_PAIR, index * HEX_PAIR + HEX_PAIR);
    const value = Number.parseInt(pair, 16);
    const blockIndex = blocks.findIndex(
      (block) => index >= block.span.start && index < block.span.end,
    );
    const block = blocks[blockIndex];
    bytes.push({
      offset: index,
      hex: pair,
      ascii:
        value >= PRINTABLE_FIRST && value <= PRINTABLE_LAST ? String.fromCharCode(value) : "·",
      region: block ? regionOf(block) : "framing",
      block: block ? blockIndex : null,
    });
  }
  return bytes;
}

export function rows<T>(items: T[], size: number = BYTES_PER_ROW): T[][] {
  const result: T[][] = [];
  for (let start = 0; start < items.length; start += size) {
    result.push(items.slice(start, start + size));
  }
  return result;
}

export function formatOffset(offset: number): string {
  return offset.toString(16).padStart(4, "0");
}
