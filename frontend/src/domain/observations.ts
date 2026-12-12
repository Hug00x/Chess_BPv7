/**
 * Pontos onde os bytes de um bundle foram observados:
 *
 * - no BPA local (``/download`` logo após a submissão, ou a entrega à aplicação);
 * - no fio, em cada ligação TCPCLv4 (tcpdump no satélite, via telemetria).
 *
 * Os bytes do fio são exatamente os que cada BPA enviou nesse salto; o
 * Previous Node Block muda de salto para salto e o resto fica igual.
 */

import type { DecodedBlock, NodeName, Observation } from "../api/types";
import { NODE_LABEL } from "./labels";

const LOCAL_AFTER_SUBMIT = "local_store_after_submit";
const DELIVERED_TO_APPLICATION = "delivered_to_application";
const HEX_PAIR = 2;

const LOCAL_TITLE: Record<string, string> = {
  [LOCAL_AFTER_SUBMIT]: "BPA local",
  [DELIVERED_TO_APPLICATION]: "Entrega à aplicação",
};

const LOCAL_PLACE: Record<string, string> = {
  [LOCAL_AFTER_SUBMIT]: "no armazenamento do BPA local, logo após a submissão",
  [DELIVERED_TO_APPLICATION]: "na entrega do BPA local ao endpoint da aplicação",
};

export function isWire(observation: Observation): boolean {
  return observation.link !== undefined;
}

function nodeText(node: NodeName | null | undefined): string {
  return node ? NODE_LABEL[node] : "nó desconhecido";
}

/** Nome curto de um ponto do BPA local (os saltos no fio mostram-se com <Route>). */
export function localTitle(observation: Observation): string {
  return LOCAL_TITLE[observation.observation_point] ?? observation.observation_point;
}

/** O salto em texto corrido: «salto de Lua para Satélite». */
export function hopPhrase(observation: Observation): string {
  return `salto de ${nodeText(observation.link?.from)} para ${nodeText(observation.link?.to)}`;
}

/** Onde os bytes foram vistos, para as notas do inspetor. */
export function observationPlace(observation: Observation): string {
  if (observation.link) return `no fio, ${hopPhrase(observation)} (TCPCLv4, capturado no satélite)`;
  return LOCAL_PLACE[observation.observation_point] ?? observation.observation_point;
}

function journeyRank(observation: Observation): number {
  if (observation.observation_point === LOCAL_AFTER_SUBMIT) return 0;
  if (isWire(observation)) return 1;
  return 2;
}

/** Ordem do percurso: BPA de origem, saltos no fio (pela hora de captura), entrega. */
export function orderObservations(observations: Observation[]): Observation[] {
  return [...observations].sort(
    (a, b) => journeyRank(a) - journeyRank(b) || a.captured_ms - b.captured_ms,
  );
}

/** O salto que toca este nó: o que saiu daqui (enviado) ou o que aqui chegou (recebido). */
export function preferredObservation(observations: Observation[], localNode: NodeName): Observation | undefined {
  return (
    observations.find((item) => item.link?.from === localNode) ??
    observations.find((item) => item.link?.to === localNode) ??
    observations[0]
  );
}

/** Salto do fio imediatamente anterior a este, para comparar blocos. */
export function previousHop(observations: Observation[], current: Observation): Observation | undefined {
  if (!isWire(current)) return undefined;
  const hops = observations.filter(isWire);
  const index = hops.indexOf(current);
  return index > 0 ? hops[index - 1] : undefined;
}

export function blockKey(block: DecodedBlock): string {
  return `${block.kind}:${block.block_type ?? "-"}:${block.block_number}`;
}

function blockBytes(observation: Observation, block: DecodedBlock): string {
  return observation.hex.slice(block.span.start * HEX_PAIR, block.span.end * HEX_PAIR);
}

/** Blocos cujos bytes diferem dos do salto de referência (ou que não existiam lá). */
export function changedBlocks(current: Observation, reference: Observation | undefined): Set<string> {
  const changed = new Set<string>();
  const before = reference?.decoded?.blocks;
  if (!reference || !before || !current.decoded) return changed;
  const previous = new Map(before.map((block) => [blockKey(block), blockBytes(reference, block)]));
  for (const block of current.decoded.blocks) {
    if (previous.get(blockKey(block)) !== blockBytes(current, block)) changed.add(blockKey(block));
  }
  return changed;
}

export function bytesOf(observation: Observation): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(observation.hex.length / HEX_PAIR);
  for (let index = 0; index < bytes.length; index += 1) {
    bytes[index] = Number.parseInt(observation.hex.slice(index * HEX_PAIR, index * HEX_PAIR + HEX_PAIR), 16);
  }
  return bytes;
}

/** Nome do ficheiro .cbor descarregado: bundle e ponto de observação. */
export function downloadName(bundleId: string, observation: Observation): string {
  const point = observation.observation_point.replace(/[^a-z0-9-]+/gi, "-");
  return `${bundleId.replace(/[^a-z0-9-]+/gi, "_")}__${point}.cbor`;
}
