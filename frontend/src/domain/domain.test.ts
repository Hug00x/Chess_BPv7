import { describe, expect, it } from "vitest";
import type { AppEvent, BpaLogEvent, Inspection, WireObservations } from "../api/types";
import {
  castlingRook,
  isLightSquare,
  needsPromotion,
  parsePlacement,
  screenOrder,
  targetsFrom,
} from "./board";
import { diagnosticLines, renderValue } from "./cbor";
import { formatDuration, shortBundleId } from "./format";
import { hexBytes } from "./hex";
import { causeOf, deriveJourneys, screenFraction } from "./journey";
import {
  blockKey,
  bytesOf,
  changedBlocks,
  orderObservations,
  preferredObservation,
  previousHop,
} from "./observations";
import realInspection from "./fixtures/inspection-new-game-delivered.json";
import realWire from "./fixtures/wire-ack-two-hops.json";

const INITIAL_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const inspection = realInspection as Inspection;
const observation = inspection.observations[0]!;
const decoded = observation.decoded!;

describe("tabuleiro", () => {
  it("lê o FEN inicial", () => {
    const pieces = parsePlacement(INITIAL_FEN);
    expect(pieces.size).toBe(32);
    expect(pieces.get("e1")).toBe("wK");
    expect(pieces.get("d8")).toBe("bQ");
    expect(pieces.get("e4")).toBeUndefined();
  });

  it("orienta o tabuleiro para cada jogador", () => {
    expect(screenOrder("white").slice(0, 2)).toEqual(["a8", "b8"]);
    expect(screenOrder("black").slice(0, 2)).toEqual(["h1", "g1"]);
    expect(isLightSquare("a1")).toBe(false);
    expect(isLightSquare("h1")).toBe(true);
  });

  it("deriva destinos e promoções da lista UCI legal", () => {
    const legal = ["e2e3", "e2e4", "a7a8q", "a7a8r", "a7a8b", "a7a8n"];
    expect(targetsFrom(legal, "e2")).toEqual(["e3", "e4"]);
    expect(targetsFrom(legal, "a7")).toEqual(["a8"]);
    expect(needsPromotion(legal, "a7", "a8")).toBe(true);
    expect(needsPromotion(legal, "e2", "e4")).toBe(false);
  });

  it("move a torre no roque mas não num rei normal", () => {
    expect(castlingRook("e1g1", "O-O")).toEqual({ from: "h1", to: "f1" });
    expect(castlingRook("e8c8", "O-O-O+")).toEqual({ from: "a8", to: "d8" });
    expect(castlingRook("e1f1", "Kf1")).toBeNull();
  });
});

describe("bundle real (fixture capturada do BPA)", () => {
  it("cada byte entre as marcas do array pertence a um bloco", () => {
    const bytes = hexBytes(observation.hex, decoded.blocks);
    expect(bytes).toHaveLength(decoded.size_bytes);
    expect(bytes[0]).toMatchObject({ hex: "9f", region: "framing" });
    expect(bytes.at(-1)).toMatchObject({ hex: "ff", region: "framing" });
    const regions = new Set(bytes.slice(1, -1).map((byte) => byte.region));
    expect(regions).toEqual(new Set(["primary", "extension", "payload"]));
  });

  it("anota a notação de diagnóstico CBOR", () => {
    const lines = diagnosticLines(decoded.diagnostic, decoded.blocks);
    expect(lines[0]?.code).toBe("[_");
    expect(lines.at(-1)?.code).toBe("]");
    const destination = lines.find((line) => line.comment?.startsWith("EID de destino"));
    expect(destination?.comment).toContain("dtn://moon/chess");
    expect(lines.some((line) => line.comment === "CRC")).toBe(true);
    expect(renderValue({ bstr: "00".repeat(40), length: 40 })).toContain("(40 bytes)");
  });
});

describe("percurso dos bundles", () => {
  const base = { moves: [], nowMs: 10_000, retainMs: 1_000, gameId: "g-1" };
  const event = (kind: string, extra: Partial<AppEvent>): AppEvent => ({
    event_id: Math.random(),
    ts_ms: 1_000,
    kind,
    game_id: "g-1",
    reference: null,
    bundle_id: null,
    detail: {},
    ...extra,
  });
  const lab = (node: BpaLogEvent["node"], kind: string, ts: number): BpaLogEvent => ({
    node,
    kind,
    ts_ms: ts,
    bundle_id: "dtn://earth/chess-1-0",
    detail: {},
  });
  const submitted = event("bundle_submitted", {
    bundle_id: "dtn://earth/chess-1-0",
    reference: "move:g-1:1",
    detail: { message_kind: "move" },
  });

  it("fica armazenado no satélite quando falta o contacto com a Lua", () => {
    const [journey] = deriveJourneys({
      ...base,
      localNode: "earth",
      appEvents: [submitted],
      labEvents: [lab("earth", "forwarded", 1_010), lab("relay", "received", 1_020), lab("relay", "waiting", 1_030)],
      lab: null,
    });
    expect(journey).toMatchObject({ stage: "relay", waiting: true, observed: true, label: "jogada · seq 1" });
  });

  it("sem telemetria, o ACK confirma a chegada", () => {
    const ack = event("ack_received", { ts_ms: 9_500, reference: "g-1:1", detail: { subject: "move" } });
    const [journey] = deriveJourneys({ ...base, localNode: "earth", appEvents: [submitted, ack], labEvents: [], lab: null });
    expect(journey).toMatchObject({ stage: "destination", delivered: true, observed: false });
  });

  it("um percurso terminado desaparece depois do tempo de retenção", () => {
    const ack = event("ack_received", { ts_ms: 2_000, reference: "g-1:1", detail: { subject: "move" } });
    expect(deriveJourneys({ ...base, localNode: "earth", appEvents: [submitted, ack], labEvents: [], lab: null })).toEqual([]);
  });

  it("o ACK de uma jogada está ligado à jogada que confirma", () => {
    const ackOf = (seq: number): BpaLogEvent => ({
      node: "moon",
      kind: "submitted",
      ts_ms: 1_005,
      bundle_id: `dtn://moon/chess-2-${seq}`,
      detail: {},
      message: { type: "ack", subject: "move", seq, game_id: "g-1" },
    });
    const journeys = deriveJourneys({
      ...base,
      nowMs: 1_100,
      localNode: "earth",
      appEvents: [submitted],
      labEvents: [ackOf(1), ackOf(2)],
      lab: null,
    });
    const [move, ackOne, ackTwo] = ["dtn://earth/chess-1-0", "dtn://moon/chess-2-1", "dtn://moon/chess-2-2"].map((id) =>
      journeys.find((journey) => journey.bundleId === id),
    );
    expect(move && ackOne && causeOf(ackOne, journeys)).toBe(move);
    expect(ackTwo && causeOf(ackTwo, journeys)).toBeUndefined();
    expect(move && causeOf(move, journeys)).toBeUndefined();
  });

  it("a Terra fica à esquerda em qualquer dos sentidos", () => {
    expect(screenFraction({ from: "earth" }, "uplink")).toBe(0.25);
    expect(screenFraction({ from: "moon" }, "uplink")).toBe(0.75);
  });

  it("uma transferência vista no fio conta como etapa observada", () => {
    const hop = (from: string, to: string, ts: number): BpaLogEvent => ({
      ...lab(from as BpaLogEvent["node"], "on_wire", ts),
      detail: { from, to, bytes: 394 },
    });
    const [up] = deriveJourneys({ ...base, localNode: "earth", appEvents: [submitted], labEvents: [hop("earth", "relay", 1_010)], lab: null });
    expect(up).toMatchObject({ stage: "uplink", observed: true });
    const [down] = deriveJourneys({
      ...base,
      localNode: "earth",
      appEvents: [submitted],
      labEvents: [hop("earth", "relay", 1_010), hop("relay", "moon", 1_020)],
      lab: null,
    });
    expect(down).toMatchObject({ stage: "downlink", observed: true });
  });

  it("ignora os bundles de partidas anteriores", () => {
    const old = event("bundle_submitted", { game_id: "g-0", bundle_id: "dtn://earth/chess-0-0", detail: { message_kind: "ack" } });
    expect(deriveJourneys({ ...base, localNode: "earth", appEvents: [old], labEvents: [], lab: null })).toEqual([]);
  });

  it("um bundle de outra partida não volta a aparecer só por estar nos logs dos BPAs", () => {
    const old = event("bundle_submitted", { game_id: "g-0", bundle_id: "dtn://earth/chess-1-0", detail: { message_kind: "move" } });
    const stillInLogs = [lab("relay", "received", 1_020), lab("relay", "waiting", 1_030)];
    expect(deriveJourneys({ ...base, localNode: "earth", appEvents: [old], labEvents: stillInLogs, lab: null })).toEqual([]);
  });

  it("um bundle cujo lifetime acabou deixa de aparecer", () => {
    const expiring = event("bundle_submitted", {
      bundle_id: "dtn://earth/chess-2-0",
      reference: "move:g-1:2",
      detail: { message_kind: "move", creation_ms: 1_000, lifetime_ms: 5_000 },
    });
    expect(deriveJourneys({ ...base, localNode: "earth", appEvents: [expiring], labEvents: [], lab: null })).toEqual([]);
  });

  it("sem telemetria, um ACK enviado sai de cena depois de deixar o BPA local", () => {
    const ack = event("bundle_submitted", { bundle_id: "dtn://earth/chess-3-0", detail: { message_kind: "ack_move" } });
    const left = event("bpa_store_removed", { ts_ms: 1_100, bundle_id: "dtn://earth/chess-3-0" });
    expect(deriveJourneys({ ...base, localNode: "earth", appEvents: [ack, left], labEvents: [], lab: null })).toEqual([]);
  });

  it("ignora as sondas de laboratório (/lab)", () => {
    const probe: BpaLogEvent = { ...lab("relay", "received", 1_000), bundle_id: "dtn://earth/lab-1-0" };
    expect(deriveJourneys({ ...base, localNode: "earth", appEvents: [], labEvents: [probe], lab: null })).toEqual([]);
  });
});

describe("formatação", () => {
  it("usa unidades legíveis", () => {
    expect(formatDuration(850)).toBe("850 ms");
    expect(formatDuration(4_200)).toBe("4,2 s");
    expect(formatDuration(272_000)).toBe("4 min 32 s");
    expect(shortBundleId("dtn://earth/chess-850432054396-0")).toBe("earth · …054396-0");
  });
});

describe("bytes de cada salto (captura real no satélite)", () => {
  const wire = (realWire as WireObservations).observations;
  const [moonToRelay, relayToEarth] = wire;

  it("ordena o percurso: BPA de origem, fio, entrega", () => {
    const ordered = orderObservations([observation, relayToEarth!, moonToRelay!]);
    expect(ordered.map((item) => item.observation_point)).toEqual([
      "link:moon-relay",
      "link:relay-earth",
      "delivered_to_application",
    ]);
  });

  it("mostra por omissão o salto que toca este nó", () => {
    expect(preferredObservation(wire, "earth")?.observation_point).toBe("link:relay-earth");
    expect(preferredObservation(wire, "moon")?.observation_point).toBe("link:moon-relay");
  });

  it("só o Previous Node Block muda entre saltos", () => {
    const changed = changedBlocks(relayToEarth!, previousHop(wire, relayToEarth!));
    const titles = relayToEarth!.decoded!.blocks.filter((block) => changed.has(blockKey(block))).map((block) => block.title);
    expect(titles).toEqual(["Previous Node Block"]);
    expect(previousHop(wire, moonToRelay!)).toBeUndefined();
  });

  it("descarrega exatamente os bytes capturados", () => {
    const bytes = bytesOf(relayToEarth!);
    expect(bytes.length).toBe(relayToEarth!.size_bytes);
    expect([...bytes.slice(0, 2)]).toEqual([0x9f, 0x89]);
  });
});
