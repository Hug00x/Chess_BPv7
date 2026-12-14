#!/usr/bin/env python3
"""Campanha T1–T4 da aplicação de xadrez sobre os BPAs dtn7-rs reais.

Condições descritas em docs/estado-validacao.md. Cada repetição usa uma partida nova e só
fala com as interfaces públicas: API HTTP das duas aplicações, contact.sh
(iptables nos contentores), logs e /status/store dos BPAs e o tcpdump do relay.

    TEST_HOOKS=1 docker compose -f infra/compose.local.yml -f infra/compose.app.yml up -d
    uv run --project backend python experiments/run_app.py --run-id app-r1

Saída em evidence/3-aplicacao/<run-id>/: events.csv, results.json, summary.json,
relay.pcap, logs dos BPAs e das aplicações, auditorias SQLite por repetição.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import hashlib
import json
import platform
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from dtn_chess.bp.codec import BundleDecodeError, decode_bundle
from dtn_chess.bp.wire import TCPCL_PORT, WireTap
from dtn_chess.telemetry.lab import ContactAction, ContactPair, DockerLab
from dtn_chess.telemetry.logparse import BpaEventKind, BpaLogEvent, parse_line

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILES = [ROOT / "infra/compose.local.yml", ROOT / "infra/compose.app.yml"]
CONTACT_SCRIPT = ROOT / "infra/contact.sh"
EVIDENCE = ROOT / "evidence/3-aplicacao"
BPA_NODES = ("earth", "relay", "moon")
APP_SERVICES = ("earth-app", "moon-app")
EARTH_URL = "http://127.0.0.1:8001"
MOON_URL = "http://127.0.0.1:8002"
CONDITION = "local_3_contentores_1_host"

FIELDS = [
    "experiment_id", "run_id", "repetition", "condition", "params", "game_id", "move_id",
    "bundle_id", "msg_type", "node", "layer", "event", "ts", "size_bytes", "final_state",
    "reason", "evidence_file",
]  # fmt: skip

# Partida fixa (T1): abertura italiana com roque e capturas, 12 meias-jogadas.
REFERENCE_GAME = [
    "e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6",
    "d2d4", "e5d4", "e1g1", "f6e4", "f1e1", "d7d5",
]  # fmt: skip
DEFAULT_REPETITIONS = 10
DEFAULT_HOLDS_S = (10, 60)
DEFAULT_LIFETIME_MS = 300_000
T3_LIFETIME_MS = 10_000
EXPIRY_GRACE_S = 20.0
WAIT_S = 20.0
POLL_S = 0.1
ACK_SETTLE_S = 1.0
HTTP_TIMEOUT_S = 10.0
CAPTURE_START_S = 1.0
TESTS = ("T1", "T2", "T3", "T4a", "T4b", "T4c")
IMAGE_ID = ["docker", "image", "inspect", "--format", "{{.Id}}"]


def utc_iso(ms: float) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat(timespec="milliseconds")


def now_ms() -> int:
    return round(time.time() * 1000)


class CheckFailed(AssertionError):
    """Critério de aceitação não cumprido numa repetição."""


def check(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


async def wait_until[T](
    probe: Callable[[], Awaitable[T]], what: str, timeout_s: float = WAIT_S
) -> T:
    deadline = time.monotonic() + timeout_s
    last: T | None = None
    while time.monotonic() < deadline:
        last = await probe()
        if last:
            return last
        await asyncio.sleep(POLL_S)
    raise CheckFailed(f"tempo esgotado ({timeout_s} s) à espera de {what}; último: {last!r}")


# ----- aplicações ------------------------------------------------------------


@dataclass
class Player:
    name: str
    url: str
    http: httpx.AsyncClient

    async def _get(self, path: str, **params: Any) -> Any:
        response = await self.http.get(self.url + path, params=params)
        response.raise_for_status()
        return response.json()

    async def _send(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        response = await self.http.request(method, self.url + path, json=body or {})
        response.raise_for_status()
        return response.json()

    async def config(self) -> dict[str, Any]:
        return await self._get("/api/config")

    async def game(self) -> dict[str, Any]:
        return (await self._get("/api/state"))["game"] or {}

    async def audit(self) -> dict[str, Any]:
        return await self._get("/api/audit")

    async def events(self) -> list[dict[str, Any]]:
        return await self._get("/api/events")

    async def new_game(self) -> str:
        return (await self._send("POST", "/api/games"))["game_id"]

    async def play(self, uci: str) -> dict[str, Any]:
        return await self._send("POST", "/api/moves", {"uci": uci})

    async def resend(self, message_key: str) -> dict[str, Any]:
        return await self._send("POST", "/api/messages/resend", {"message_key": message_key})

    async def set_lifetime(self, lifetime_ms: int) -> None:
        await self._send("PUT", "/api/settings", {"bundle_lifetime_ms": lifetime_ms})

    async def drop_next_ack(self) -> None:
        await self._send("POST", "/api/test/drop-next-ack")

    async def send_raw(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._send("POST", "/api/test/send-raw", {"payload": payload})

    async def seq_applied(self, seq: int) -> dict[str, Any] | None:
        game = await self.game()
        return game if game.get("last_applied_seq", 0) >= seq else None

    async def acknowledged(self) -> dict[str, Any] | None:
        audit = await self.audit()
        return audit if audit["awaiting_ack"] == [] else None


# ----- repetição -------------------------------------------------------------


@dataclass(frozen=True)
class ContactChange:
    """Instantes no relógio do executor: antes de pedir a mudança e depois de aplicada."""

    requested_ms: int
    applied_ms: int


@dataclass
class Repetition:
    test: str
    index: int
    params: dict[str, Any]
    game_id: str = ""
    started_ms: int = 0
    finished_ms: int = 0
    passed: bool = False
    error: str | None = None
    checks: dict[str, Any] = field(default_factory=dict)
    lab_rows: list[dict[str, Any]] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.test}-{self.index:02d}"


class Campaign:
    def __init__(self, args: argparse.Namespace, http: httpx.AsyncClient) -> None:
        self.args = args
        self.output = EVIDENCE / args.run_id
        self.output.mkdir(parents=True, exist_ok=False)
        (self.output / "audits").mkdir()
        self.lab = DockerLab(compose_files=COMPOSE_FILES, contact_script=CONTACT_SCRIPT)
        self.earth = Player("earth", EARTH_URL, http)
        self.moon = Player("moon", MOON_URL, http)
        self.containers: dict[str, str] = {}
        self.bpa_events: list[BpaLogEvent] = []
        self.repetitions: list[Repetition] = []
        self._tasks: list[asyncio.Task[None]] = []

    # ----- infraestrutura ---------------------------------------------------

    async def start(self) -> None:
        self.containers = await self.lab.containers()
        missing = set(BPA_NODES + APP_SERVICES) - self.containers.keys()
        check(not missing, f"contentores em falta: {sorted(missing)}")
        for player in (self.earth, self.moon):
            check(
                (await player.config())["test_hooks_enabled"], "TEST_HOOKS=1 é necessário (T4b/T4c)"
            )
        await self.restore_contacts()
        for service in BPA_NODES + APP_SERVICES:
            self._tasks.append(asyncio.create_task(self._follow(service)))
        self._tasks.append(asyncio.create_task(self._capture()))
        await asyncio.sleep(CAPTURE_START_S)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _follow(self, service: str) -> None:
        with (self.output / f"{service}.log").open("w", encoding="utf-8") as sink:
            async for line in self.lab.follow_logs(self.containers[service]):
                sink.write(line)
                sink.flush()
                if service in BPA_NODES and (event := parse_line(service, line)) is not None:
                    self.bpa_events.append(event)

    async def _capture(self) -> None:
        with (self.output / "relay.pcap").open("wb") as sink:
            async for chunk in self.lab.capture(self.containers["relay"], TCPCL_PORT):
                sink.write(chunk)
                sink.flush()

    async def contact(
        self, rep: Repetition, action: ContactAction, pair: ContactPair
    ) -> ContactChange:
        requested_ms = now_ms()
        observed = await self.lab.set_contact(pair, action)
        change = ContactChange(requested_ms, now_ms())
        rep.lab_rows.append(
            {
                "node": pair.value,
                "layer": "lab",
                "event": f"contact_{action.value}",
                "ts": utc_iso(change.applied_ms),
                "reason": observed,
                "evidence_file": "commands",
            }
        )
        return change

    async def restore_contacts(self) -> None:
        for pair in ContactPair:
            await self.lab.set_contact(pair, ContactAction.OPEN)

    async def relay_holds(self, bundle_id: str) -> bool:
        return any(
            entry.bundle_id == bundle_id for entry in await self.lab.store(self.containers["relay"])
        )

    def logged(self, node: str, kind: BpaEventKind, bundle_id: str) -> list[BpaLogEvent]:
        """Eventos `kind` do BPA `node` para `bundle_id` já lidos dos logs, por ordem."""
        return [
            e
            for e in self.bpa_events
            if e.node == node and e.kind is kind and e.bundle_id == bundle_id
        ]

    async def first_logged(
        self, node: str, kind: BpaEventKind, bundle_id: str, timeout_s: float = WAIT_S
    ) -> BpaLogEvent:
        events = await wait_until(
            _sync(lambda: self.logged(node, kind, bundle_id)),
            f"«{kind.value}» de {bundle_id} no log de {node}",
            timeout_s,
        )
        return events[0]

    # ----- ciclo de cada repetição --------------------------------------------

    async def run(self, test: str, index: int, params: dict[str, Any]) -> None:
        rep = Repetition(test, index, params)
        self.repetitions.append(rep)
        scenario = SCENARIOS[test]
        rep.started_ms = now_ms()
        try:
            rep.game_id = await self.start_game()
            rep.checks = await scenario(self, rep)
            rep.passed = True
        except (CheckFailed, httpx.HTTPError) as error:
            rep.error = f"{type(error).__name__}: {error}"
        finally:
            await self.restore_contacts()
            await self.earth.set_lifetime(DEFAULT_LIFETIME_MS)
            await asyncio.sleep(ACK_SETTLE_S)
            rep.finished_ms = now_ms()
            await self._save_audits(rep)
        status = "ok" if rep.passed else f"FALHOU ({rep.error})"
        print(f"{rep.label} {rep.game_id}: {status}", flush=True)

    async def start_game(self) -> str:
        game_id = await self.earth.new_game()
        for player in (self.earth, self.moon):
            await wait_until(
                lambda player=player: _active(player, game_id),
                f"partida {game_id} em {player.name}",
            )
        return game_id

    async def _save_audits(self, rep: Repetition) -> None:
        for player in (self.earth, self.moon):
            with contextlib.suppress(httpx.HTTPError):
                audit = await player.audit()
                path = self.output / "audits" / f"{rep.label}-{player.name}.json"
                path.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")


async def _active(player: Player, game_id: str) -> bool:
    game = await player.game()
    return game.get("game_id") == game_id and game.get("status") == "active"


# ----- cenários (T1–T4) --------------------------------------------------------


async def t1_reference(c: Campaign, rep: Repetition) -> dict[str, Any]:
    """Contactos abertos; partida fixa nos dois sentidos; FEN final igual."""
    for seq, uci in enumerate(REFERENCE_GAME, start=1):
        player, opponent = (c.earth, c.moon) if seq % 2 else (c.moon, c.earth)
        await player.play(uci)
        await wait_until(
            lambda o=opponent, s=seq: o.seq_applied(s), f"seq {seq} em {opponent.name}"
        )
    earth, moon = await _settled(c)
    check(earth["fen"] == moon["fen"], "FEN final diferente")
    _applied_once(moon, earth)
    return {"fen": earth["fen"], "moves": len(REFERENCE_GAME)}


async def t2_isolation(c: Campaign, rep: Repetition) -> dict[str, Any]:
    """Jogada retida no relay; relay isolado `hold_s`; entrega posterior sem reenvio."""
    hold_s = rep.params["hold_s"]
    closed = await c.contact(rep, ContactAction.CLOSE, ContactPair.SAT_MOON)
    move = await c.earth.play("e2e4")
    bundle_id = (await _transmissions(c.earth, move["move_id"]))[0]["bundle_id"]
    await wait_until(lambda: c.relay_holds(bundle_id), "jogada guardada no relay")
    await c.contact(rep, ContactAction.CLOSE, ContactPair.EARTH_SAT)
    fen_before = (await c.moon.game())["fen"]
    await asyncio.sleep(hold_s)
    check(await c.relay_holds(bundle_id), "o relay deixou de ter a jogada durante o isolamento")
    check((await c.moon.game())["fen"] == fen_before, "o tabuleiro da Lua mudou antes do contacto")
    opened = await c.contact(rep, ContactAction.OPEN, ContactPair.SAT_MOON)
    await wait_until(lambda: c.moon.seq_applied(1), "entrega na Lua")
    received = await c.first_logged("relay", BpaEventKind.RECEIVED, bundle_id)
    forwarded = await c.first_logged("relay", BpaEventKind.FORWARDED, bundle_id)
    check(forwarded.ts_ms >= opened.requested_ms, "o relay entregou antes de abrir o contacto")
    await c.contact(rep, ContactAction.OPEN, ContactPair.EARTH_SAT)
    earth, moon = await _settled(c)
    check(len(await _transmissions(c.earth, move["move_id"])) == 1, "houve reenvio")
    _applied_once(moon, earth)
    return {
        "bundle_id": bundle_id,
        "hold_s": hold_s,
        "sat_moon_closed_ms": opened.requested_ms - closed.applied_ms,
        "relay_retention_ms": forwarded.ts_ms - received.ts_ms,
        "forwarded_after_open_ms": forwarded.ts_ms - opened.requested_ms,
        "relay_failed_attempts": len(c.logged("relay", BpaEventKind.FORWARD_FAILED, bundle_id)),
        "fen": moon["fen"],
    }


async def t3_expiry(c: Campaign, rep: Repetition) -> dict[str, Any]:
    """Lifetime menor que o isolamento: expira no relay sem chegar à Lua; o reenvio
    da mesma jogada lógica num bundle novo aplica-a uma só vez."""
    await c.earth.set_lifetime(T3_LIFETIME_MS)
    await c.contact(rep, ContactAction.CLOSE, ContactPair.SAT_MOON)
    move = await c.earth.play("d2d4")
    first = (await _transmissions(c.earth, move["move_id"]))[0]["bundle_id"]
    await wait_until(lambda: c.relay_holds(first), "jogada guardada no relay")
    await c.contact(rep, ContactAction.CLOSE, ContactPair.EARTH_SAT)
    expiry = await c.first_logged(
        "relay", BpaEventKind.EXPIRED, first, T3_LIFETIME_MS / 1000 + EXPIRY_GRACE_S
    )
    check(not await c.relay_holds(first), "bundle expirado ainda no armazenamento do relay")
    for pair in (ContactPair.SAT_MOON, ContactPair.EARTH_SAT):
        await c.contact(rep, ContactAction.OPEN, pair)
    await asyncio.sleep(ACK_SETTLE_S)
    check((await c.moon.game())["last_applied_seq"] == 0, "jogada expirada foi aplicada")
    resent = await c.earth.resend(f"move:{rep.game_id}:1")
    await wait_until(lambda: c.moon.seq_applied(1), "reenvio aplicado na Lua")
    earth, moon = await _settled(c)
    bundles = [t["bundle_id"] for t in await _transmissions(c.earth, move["move_id"])]
    check(
        bundles == [first, resent["bundle_id"]] and first != resent["bundle_id"], "IDs inesperados"
    )
    check(not c.logged("moon", BpaEventKind.RECEIVED, first), "o bundle expirado chegou à Lua")
    check(moon["duplicates_detected"] == 0, "duplicado inesperado")
    _applied_once(moon, earth)
    return {
        "expired_bundle": first,
        "expiry_logged": utc_iso(expiry.ts_ms),
        "relay_failed_attempts": len(c.logged("relay", BpaEventKind.FORWARD_FAILED, first)),
        "resent_bundle": bundles[1],
    }


async def t4a_duplicate(c: Campaign, rep: Repetition) -> dict[str, Any]:
    """Reenvio da mesma jogada lógica num bundle novo: uma aplicação, ACK repetido."""
    move = await c.earth.play("e2e4")
    await wait_until(lambda: c.moon.seq_applied(1), "entrega na Lua")
    await wait_until(c.earth.acknowledged, "ACK na Terra")
    await c.earth.resend(f"move:{rep.game_id}:1")
    await wait_until(lambda: _duplicates(c.moon, 1), "duplicado detetado na Lua")
    await wait_until(lambda: _decisions(c.earth, "ack_duplicate"), "ACK repetido na Terra")
    earth, moon = await _settled(c)
    bundles = [t["bundle_id"] for t in await _transmissions(c.earth, move["move_id"])]
    check(len(set(bundles)) == 2, "o reenvio não usou um bundle novo")
    _applied_once(moon, earth)
    return {"bundles": bundles, "duplicates_detected": moon["duplicates_detected"]}


async def t4b_lost_ack(c: Campaign, rep: Repetition) -> dict[str, Any]:
    """ACK descartado por instrumentação; a jogada seguinte confirma implicitamente."""
    await c.moon.drop_next_ack()
    move = await c.earth.play("d2d4")
    await wait_until(lambda: c.moon.seq_applied(1), "entrega na Lua")
    await asyncio.sleep(ACK_SETTLE_S)
    check((await c.earth.audit())["awaiting_ack"] == [move["move_id"]], "o ACK não foi descartado")
    await c.moon.play("d7d5")
    await wait_until(lambda: c.earth.seq_applied(2), "resposta da Lua na Terra")
    earth, moon = await _settled(c)
    check(earth["implicit_acks"] == 1, "confirmação implícita não registada")
    _applied_once(moon, earth)
    return {"implicit_acks": earth["implicit_acks"], "fen": earth["fen"]}


async def t4c_future_seq(c: Campaign, rep: Repetition) -> dict[str, Any]:
    """Sequência do futuro rejeitada; depois a ordem correta converge."""
    start = (await c.earth.game())["fen"]
    future_seq = 3  # ímpar (brancas, a Terra) e > n + 1 numa partida nova
    await c.earth.send_raw(
        {
            "schema_version": 1,
            "type": "move",
            "game_id": rep.game_id,
            "move_id": f"{rep.game_id}:{future_seq}",
            "seq": future_seq,
            "player": "white",
            "move": "e2e4",
            "fen_before": start,
            "fen_after": start,
        }
    )
    await wait_until(lambda: _rejected(c.moon, "future_seq"), "rejeição FUTURE_SEQ")
    check((await c.moon.game())["fen"] == start, "a mensagem do futuro mexeu no tabuleiro")
    await c.earth.play("e2e4")
    await wait_until(lambda: c.moon.seq_applied(1), "jogada seq 1 na Lua")
    earth, moon = await _settled(c)
    _applied_once(moon, earth)
    return {"rejections": moon["rejections"], "fen": moon["fen"]}


SCENARIOS: dict[str, Callable[[Campaign, Repetition], Awaitable[dict[str, Any]]]] = {
    "T1": t1_reference,
    "T2": t2_isolation,
    "T3": t3_expiry,
    "T4a": t4a_duplicate,
    "T4b": t4b_lost_ack,
    "T4c": t4c_future_seq,
}


def _sync[T](probe: Callable[[], T]) -> Callable[[], Awaitable[T]]:
    async def wrapper() -> T:
        return probe()

    return wrapper


async def _settled(c: Campaign) -> tuple[dict[str, Any], dict[str, Any]]:
    """Auditorias dos dois lados depois de todas as jogadas confirmadas."""
    earth = await wait_until(c.earth.acknowledged, "Terra sem jogadas por confirmar")
    moon = await wait_until(c.moon.acknowledged, "Lua sem jogadas por confirmar")
    return earth, moon


def _applied_once(*audits: dict[str, Any]) -> None:
    for audit in audits:
        counts = set(audit["applications_per_move"].values())
        check(counts <= {1}, f"aplicações por jogada: {audit['applications_per_move']}")


async def _transmissions(player: Player, move_id: str) -> list[dict[str, Any]]:
    key = f"move:{move_id}"
    return [t for t in (await player.audit())["transmissions"] if t["message_key"] == key]


async def _duplicates(player: Player, count: int) -> bool:
    return (await player.audit())["duplicates_detected"] >= count


async def _decisions(player: Player, decision: str) -> list[dict[str, Any]]:
    return [r for r in (await player.audit())["receptions"] if r["decision"] == decision]


async def _rejected(player: Player, reason: str) -> bool:
    return (await player.audit())["rejections"].get(reason, 0) >= 1


# ----- CSV e resumo ------------------------------------------------------------


@dataclass(frozen=True)
class BundleInfo:
    msg_type: str
    move_id: str


def wire_hops(pcap: Path, addresses: dict[str, str]) -> list[dict[str, Any]]:
    hops = []
    for bundle in WireTap(TCPCL_PORT).feed(pcap.read_bytes()):
        try:
            bundle_id = decode_bundle(bundle.data).bundle_id
        except BundleDecodeError:
            continue
        hops.append(
            {
                "bundle_id": bundle_id,
                "ts_ms": bundle.ts_ms,
                "size": len(bundle.data),
                "from": addresses.get(bundle.src, bundle.src),
                "to": addresses.get(bundle.dst, bundle.dst),
            }
        )
    return hops


def bundles_of(audits: dict[str, dict[str, Any]]) -> dict[str, BundleInfo]:
    known: dict[str, BundleInfo] = {}
    for audit in audits.values():
        for t in audit.get("transmissions", []):
            kind, _, reference = t["message_key"].partition(":")
            known[t["bundle_id"]] = BundleInfo(kind, reference)
        for r in audit.get("receptions", []):
            known.setdefault(r["bundle_id"], BundleInfo(r["kind"] or "", r["reference"] or ""))
    return known


def csv_rows(
    c: Campaign,
    rep: Repetition,
    app_events: dict[str, list[dict[str, Any]]],
    hops: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    audits = {
        side: json.loads(
            (c.output / "audits" / f"{rep.label}-{side}.json").read_text(encoding="utf-8")
        )
        for side in ("earth", "moon")
        if (c.output / "audits" / f"{rep.label}-{side}.json").exists()
    }
    bundles = bundles_of(audits)
    base = {
        "experiment_id": rep.test,
        "run_id": c.args.run_id,
        "repetition": rep.index,
        "condition": CONDITION,
        "params": json.dumps(rep.params, sort_keys=True),
        "game_id": rep.game_id,
    }
    rows = [{**base, **row} for row in rep.lab_rows]
    for side, events in app_events.items():
        for event in events:
            if event["game_id"] != rep.game_id:
                continue
            info = bundles.get(event["bundle_id"] or "")
            detail = event["detail"]
            rows.append(
                {
                    **base,
                    "move_id": info.move_id if info else (event["reference"] or ""),
                    "bundle_id": event["bundle_id"] or "",
                    "msg_type": info.msg_type if info else "",
                    "node": side,
                    "layer": "app",
                    "event": event["kind"],
                    "ts": utc_iso(event["ts_ms"]),
                    "size_bytes": detail.get("payload_bytes", ""),
                    "reason": detail.get("reason", ""),
                    "evidence_file": f"{side}-app.log",
                }
            )
    for event in c.bpa_events:
        info = bundles.get(event.bundle_id or "")
        if info is None or not rep.started_ms <= event.ts_ms <= rep.finished_ms:
            continue
        rows.append(
            {
                **base,
                "move_id": info.move_id,
                "bundle_id": event.bundle_id,
                "msg_type": info.msg_type,
                "node": event.node,
                "layer": "bpa",
                "event": event.kind.value,
                "ts": utc_iso(event.ts_ms),
                "reason": event.detail.get("peer", ""),
                "evidence_file": f"{event.node}.log",
            }
        )
    for hop in hops:
        info = bundles.get(hop["bundle_id"])
        if info is None:
            continue
        rows.append(
            {
                **base,
                "move_id": info.move_id,
                "bundle_id": hop["bundle_id"],
                "msg_type": info.msg_type,
                "node": f"{hop['from']}->{hop['to']}",
                "layer": "wire",
                "event": "tcpcl_transfer",
                "ts": utc_iso(hop["ts_ms"]),
                "size_bytes": hop["size"],
                "evidence_file": "relay.pcap",
            }
        )
    for side, audit in audits.items():
        rows.append(
            {
                **base,
                "node": side,
                "layer": "app",
                "event": "final_state",
                "ts": utc_iso(rep.finished_ms),
                "final_state": audit["fen"],
                "reason": "passed" if rep.passed else rep.error,
                "evidence_file": f"audits/{rep.label}-{side}.json",
            }
        )
    return sorted(rows, key=lambda row: row["ts"])


def sha256sums(folder: Path) -> str:
    lines = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.name != "SHA256SUMS"):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(folder)}")
    return "\n".join(lines) + "\n"


def versions() -> dict[str, str | bool]:
    def run(command: list[str]) -> str:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        return (result.stdout or result.stderr).strip()

    return {
        "git_commit": run(["git", "rev-parse", "HEAD"]),
        # As aplicações correm com o código montado da árvore de trabalho (compose.dev.yml):
        # alterações por registar tornariam o commit acima insuficiente para reproduzir.
        "git_tracked_changes": bool(run(["git", "status", "--porcelain", "--untracked-files=no"])),
        "bpa_image": run([*IMAGE_ID, "dtn-chess-bpa:dc26e2ad-crc1"]),
        "app_image": run([*IMAGE_ID, "dtn-chess-app:local"]),
        "python": platform.python_version(),
        "host": platform.platform(),
    }


def condition_name(test: str, params: dict[str, Any]) -> str:
    return f"{test}-{params['hold_s']}s" if "hold_s" in params else test


def passed_by_condition(results: list[dict[str, Any]]) -> dict[str, str]:
    """«concluídas com sucesso / executadas» por condição (ex.: T2-60s: 10/10)."""
    totals: dict[str, list[int]] = {}
    for result in results:
        counts = totals.setdefault(condition_name(result["test"], result["params"]), [0, 0])
        counts[0] += int(result["passed"])
        counts[1] += 1
    return {name: f"{passed}/{total}" for name, (passed, total) in totals.items()}


# ----- principal ---------------------------------------------------------------


async def main(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_S) as http:
        campaign = Campaign(args, http)
        params = {
            "run_id": args.run_id,
            "repetitions": args.repetitions,
            "tests": args.tests,
            "holds_s": args.holds,
            "condition": CONDITION,
            "reference_game": REFERENCE_GAME,
            "t3_lifetime_ms": T3_LIFETIME_MS,
            "started": utc_iso(now_ms()),
        }
        (campaign.output / "params.json").write_text(json.dumps(params, indent=2), encoding="utf-8")
        await campaign.start()
        try:
            for test in args.tests:
                variants = [{"hold_s": hold} for hold in args.holds] if test == "T2" else [{}]
                for variant in variants:
                    for index in range(1, args.repetitions + 1):
                        await campaign.run(test, index, variant)
        finally:
            await campaign.restore_contacts()
            await campaign.stop()
        app_events = {"earth": await campaign.earth.events(), "moon": await campaign.moon.events()}
        addresses = await campaign.lab.addresses(campaign.containers)

    hops = wire_hops(campaign.output / "relay.pcap", addresses)
    with (campaign.output / "events.csv").open("w", newline="", encoding="utf-8") as sink:
        writer = csv.DictWriter(sink, fieldnames=FIELDS, restval="")
        writer.writeheader()
        for rep in campaign.repetitions:
            writer.writerows(csv_rows(campaign, rep, app_events, hops))
    results = [
        {"test": rep.test, "repetition": rep.index, "params": rep.params, "game_id": rep.game_id,
         "passed": rep.passed, "error": rep.error, "started": utc_iso(rep.started_ms),
         "finished": utc_iso(rep.finished_ms), "checks": rep.checks}
        for rep in campaign.repetitions
    ]  # fmt: skip
    (campaign.output / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    summary = {
        "run_id": args.run_id,
        "condition": CONDITION,
        "host_count": 1,
        "versions": versions(),
        "application_validated": all(r["passed"] for r in results),
        "passed": passed_by_condition(results),
        "planned_per_condition": args.repetitions,
        "timing": "timestamps das aplicações, dos logs dos BPAs e do pcap; mesmo relógio (um host)",
    }
    (campaign.output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (campaign.output / "SHA256SUMS").write_text(sha256sums(campaign.output), encoding="utf-8")
    print(json.dumps(summary["passed"], indent=2))
    return 0 if summary["application_validated"] else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--repetitions", type=int, default=DEFAULT_REPETITIONS)
    parser.add_argument("--tests", nargs="+", choices=TESTS, default=list(TESTS))
    parser.add_argument("--holds", nargs="+", type=int, default=list(DEFAULT_HOLDS_S))
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(parse_args())))
