#!/usr/bin/env python3
"""Métricas e figuras da campanha da aplicação (evidence/app/<run-id>).

Lê só a evidência gravada por run_app.py (events.csv, results.json, relay.pcap)
e escreve:

    experiments/results/<run-id>/metrics.json   valores usados no póster e nos docs
    experiments/results/<run-id>/resumo.md      tabelas (a «vista de tabela» das figuras)
    experiments/figures/<run-id>/*.{svg,png}    figuras em modo claro e escuro

    uv run --project backend --group analysis python experiments/analyze.py --run-id app-r1

Definições (docs/plano-experiencias.md): latências na camada da aplicação, com
timestamps do mesmo relógio (um host); percentis com interpolação linear
(statistics.quantiles, method="inclusive", equivalente ao tipo 7 / numpy linear).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from dtn_chess.bp.codec import BlockType, BundleDecodeError, decode_bundle
from dtn_chess.bp.wire import TCPCL_PORT, WireTap

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence/app"
RESULTS = ROOT / "experiments/results"
FIGURES = ROOT / "experiments/figures"

NODE_LABEL = {"earth": "Terra", "moon": "Lua", "relay": "Satélite (relay)"}
MESSAGE_LABEL = {
    "move": "Jogada",
    "ack_move": "ACK de jogada",
    "new_game": "Nova partida",
    "ack_new_game": "ACK de nova partida",
}
FIRST_HOP = "earth->relay"
# Endereços fixos de infra/compose.local.yml (o relay tem um em cada rede).
LAB_ADDRESSES = {
    "172.30.71.2": "earth",
    "172.30.71.3": "relay",
    "172.30.72.2": "relay",
    "172.30.72.3": "moon",
}
PERCENTILES = (50, 95)
PERCENT_CUTS = 100
JITTER_SEED = 7
CBOR_ARRAY_DELIMITERS = 2  # 0x9f ... 0xff à volta dos blocos (array de comprimento indefinido)
MS_PER_S = 1000


# ----- estatística ---------------------------------------------------------------


@dataclass(frozen=True)
class Summary:
    n: int
    p50: float
    p95: float
    mean: float
    min: float
    max: float


def percentile(values: list[float], q: int) -> float:
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=PERCENT_CUTS, method="inclusive")[q - 1]


def summarize(values: Iterable[float]) -> Summary | None:
    data = sorted(values)
    if not data:
        return None
    p50, p95 = (percentile(data, q) for q in PERCENTILES)
    return Summary(len(data), p50, p95, statistics.fmean(data), data[0], data[-1])


def ts_ms(text: str) -> float:
    return datetime.fromisoformat(text).timestamp() * MS_PER_S


# ----- leitura da evidência ------------------------------------------------------


OUTBOX_KINDS = frozenset({"move", "new_game", "ack_move", "ack_new_game"})


def with_reference_type(row: dict[str, str]) -> dict[str, str]:
    """Completa uma linha da aplicação sem tipo a partir da referência do outbox.

    Quando o run_app.py não encontrou o bundle na captura, a linha ficou com a
    referência (``move:<partida>:<seq>``, ``new_game:<partida>``) em ``move_id`` e
    ``msg_type`` vazio. O tipo é o prefixo; o move_id de uma jogada é o resto.
    """
    kind, _, rest = row["move_id"].partition(":")
    if row["layer"] != "app" or row["msg_type"] or kind not in OUTBOX_KINDS:
        return row
    move_id = rest if kind == "move" else row["move_id"]
    return {**row, "msg_type": kind, "move_id": move_id}


@dataclass(frozen=True)
class Evidence:
    run_id: str
    folder: Path
    rows: list[dict[str, str]]
    results: list[dict[str, Any]]
    summary: dict[str, Any]

    @classmethod
    def load(cls, run_id: str) -> Evidence:
        folder = EVIDENCE / run_id
        with (folder / "events.csv").open(encoding="utf-8") as source:
            rows = [with_reference_type(row) for row in csv.DictReader(source)]
        return cls(
            run_id,
            folder,
            rows,
            json.loads((folder / "results.json").read_text(encoding="utf-8")),
            json.loads((folder / "summary.json").read_text(encoding="utf-8")),
        )

    def app(self, test: str, event: str) -> list[dict[str, str]]:
        return [
            r
            for r in self.rows
            if r["experiment_id"] == test and r["layer"] == "app" and r["event"] == event
        ]


# ----- T1: latência e RTT ----------------------------------------------------------


def t1_latency(ev: Evidence) -> dict[str, dict[str, list[float]]]:
    """Amostras (ms) por métrica e por nó emissor da jogada."""
    sent: dict[tuple[str, str], tuple[str, float]] = {}
    for r in ev.app("T1", "bundle_submitted"):
        if r["msg_type"] == "move" and r["reason"] == "initial":
            sent[(r["repetition"], r["move_id"])] = (r["node"], ts_ms(r["ts"]))
    applied = {
        (r["repetition"], r["move_id"]): ts_ms(r["ts"]) for r in ev.app("T1", "move_applied")
    }
    acked = {
        (r["repetition"], r["move_id"], r["node"]): ts_ms(r["ts"])
        for r in ev.app("T1", "ack_received")
    }
    samples: dict[str, dict[str, list[float]]] = {
        "one_way": defaultdict(list),
        "rtt": defaultdict(list),
    }
    for (rep, move_id), (sender, start) in sent.items():
        if (end := applied.get((rep, move_id))) is not None:
            samples["one_way"][sender].append(end - start)
        if (ack := acked.get((rep, move_id, sender))) is not None:
            samples["rtt"][sender].append(ack - start)
    return {metric: dict(by_sender) for metric, by_sender in samples.items()}


# ----- T2: retenção no relay ------------------------------------------------------


def t2_retention(ev: Evidence) -> dict[int, dict[str, list[float]]]:
    """Por isolamento programado (s): retenção (relay), contacto fechado e atraso pós-abertura."""
    by_hold: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for result in ev.results:
        if result["test"] != "T2" or not result["passed"]:
            continue
        checks = result["checks"]
        series = by_hold[checks["hold_s"]]
        series["relay_retention_ms"].append(checks["relay_retention_ms"])
        series["sat_moon_closed_ms"].append(checks["sat_moon_closed_ms"])
        series["forwarded_after_open_ms"].append(checks["forwarded_after_open_ms"])
        series["relay_failed_attempts"].append(checks["relay_failed_attempts"])
    return {hold: dict(series) for hold, series in sorted(by_hold.items())}


# ----- bytes por camada -----------------------------------------------------------


@dataclass(frozen=True)
class BundleBytes:
    bundle_id: str
    msg_type: str
    hop: str
    json: int
    payload_block: int
    extension_blocks: int
    primary_block: int
    bundle: int
    tcpcl: int


def bytes_per_layer(ev: Evidence, addresses: dict[str, str]) -> list[BundleBytes]:
    kinds = {
        r["bundle_id"]: r["msg_type"]
        for r in ev.rows
        if r["layer"] == "app" and r["event"] == "bundle_submitted" and r["msg_type"]
    }
    measured = []
    for transfer in WireTap(TCPCL_PORT).feed((ev.folder / "relay.pcap").read_bytes()):
        try:
            decoded = decode_bundle(transfer.data)
        except BundleDecodeError:
            continue
        kind = kinds.get(decoded.bundle_id)
        if kind is None or decoded.payload is None:
            continue
        spans: dict[str, int] = defaultdict(int)
        for block in decoded.blocks:
            if block.kind == "primary":
                spans["primary"] += block.span.length
            elif block.block_type == BlockType.PAYLOAD:
                spans["payload"] += block.span.length
            else:
                spans["extension"] += block.span.length
        sender = addresses.get(transfer.src, transfer.src)
        hop = f"{sender}->{addresses.get(transfer.dst, transfer.dst)}"
        measured.append(
            BundleBytes(
                decoded.bundle_id,
                kind,
                hop,
                len(decoded.payload),
                spans["payload"],
                spans["extension"],
                spans["primary"],
                len(transfer.data),
                transfer.message_bytes,
            )
        )
    return measured


def median_bytes(measured: list[BundleBytes], hop: str) -> dict[str, dict[str, float]]:
    grouped: dict[str, list[BundleBytes]] = defaultdict(list)
    for item in measured:
        if item.hop == hop:
            grouped[item.msg_type].append(item)
    return {
        kind: {
            name: statistics.median(getattr(item, name) for item in items)
            for name in (
                "json",
                "payload_block",
                "extension_blocks",
                "primary_block",
                "bundle",
                "tcpcl",
            )
        }
        | {"n": len(items)}
        for kind, items in grouped.items()
    }


def hop_growth(measured: list[BundleBytes]) -> list[int]:
    """Bytes ganhos entre saltos pelo mesmo bundle (o Previous Node Block muda de nó)."""
    sizes: dict[str, dict[str, int]] = defaultdict(dict)
    for item in measured:
        sizes[item.bundle_id][item.hop] = item.bundle
    return sorted(
        {
            size - hops[FIRST_HOP]
            for hops in sizes.values()
            if FIRST_HOP in hops
            for hop, size in hops.items()
            if hop != FIRST_HOP
        }
    )


# ----- entregas e resultados --------------------------------------------------------


def delivery(ev: Evidence) -> dict[str, dict[str, int]]:
    """Por condição: jogadas únicas e bundles submetidos/entregues; expirados no BPA."""
    names = {r["game_id"]: condition(r["experiment_id"], json.loads(r["params"])) for r in ev.rows}
    out: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "moves": set(),
            "moves_applied": set(),
            "bundles": set(),
            "delivered": set(),
            "expired": set(),
        }
    )
    for r in ev.rows:
        bucket = out[names[r["game_id"]]]
        if r["layer"] == "app" and r["event"] == "bundle_submitted":
            bucket["bundles"].add(r["bundle_id"])
            if r["msg_type"] == "move":
                bucket["moves"].add(r["move_id"])
        elif r["layer"] == "app" and r["event"] == "bundle_delivered":
            bucket["delivered"].add(r["bundle_id"])
        elif r["layer"] == "app" and r["event"] == "move_applied":
            bucket["moves_applied"].add(r["move_id"])
        elif r["layer"] == "bpa" and r["event"] == "expired":
            bucket["expired"].add(r["bundle_id"])
    return {
        name: {
            "jogadas_submetidas": len(b["moves"]),
            "jogadas_aplicadas": len(b["moves"] & b["moves_applied"]),
            "bundles_submetidos": len(b["bundles"]),
            "bundles_entregues": len(b["bundles"] & b["delivered"]),
            "bundles_expirados": len(b["bundles"] & b["expired"]),
            "bundles_pendentes": len(b["bundles"] - b["delivered"] - b["expired"]),
        }
        for name, b in sorted(out.items())
    }


def condition(test: str, params: dict[str, Any]) -> str:
    return f"{test}-{params['hold_s']}s" if "hold_s" in params else test


# ----- figuras ------------------------------------------------------------------------


@dataclass(frozen=True)
class Theme:
    name: str
    surface: str
    ink: str
    ink_secondary: str
    grid: str
    axis: str
    series: tuple[str, str, str]


# Paleta de referência (slots 1-3, validados em pares adjacentes) e tinta do sistema;
# o modo escuro usa a superfície dos painéis da interface.
LIGHT = Theme(
    "claro",
    "#ffffff",
    "#191919",
    "#666666",
    "#e7e7e7",
    "#c2c2c2",
    ("#257de0", "#f47230", "#00b894"),
)
DARK = Theme(
    "escuro",
    "#111b2b",
    "#eef3fb",
    "#8c9db8",
    "#213149",
    "#2f4566",
    ("#338ced", "#e76624", "#00a888"),
)
FONT = "Lato"
DOT_SIZE = 34  # pontos² (~8 px a 200 dpi)
LINE_WIDTH = 2.0
REFERENCE_WIDTH = 1.5
REFERENCE_DASH = (0, (4, 2.7))
BAR_HEIGHT = 0.42
JITTER = 0.18
DPI = 200


def style(theme: Theme) -> None:
    plt.rcParams.update(
        {
            "font.family": FONT,
            "font.size": 10,
            "svg.fonttype": "path",
            "figure.facecolor": theme.surface,
            "axes.facecolor": theme.surface,
            "axes.edgecolor": theme.axis,
            "axes.labelcolor": theme.ink_secondary,
            "axes.titlecolor": theme.ink,
            "axes.titlesize": 11,
            "axes.titleweight": "bold",
            "axes.titlelocation": "left",
            "xtick.color": theme.ink_secondary,
            "ytick.color": theme.ink,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "axes.grid.axis": "x",
            "grid.color": theme.grid,
            "grid.linewidth": 0.8,
            "text.color": theme.ink,
            "legend.frameon": False,
        }
    )


def jitter(count: int) -> list[float]:
    rng = random.Random(JITTER_SEED)
    return [rng.uniform(-JITTER, JITTER) for _ in range(count)]


def strip(ax: Any, row: int, values: list[float], theme: Theme, unit: str) -> None:
    """Uma linha de pontos (uma amostra cada) com p50 (contínua) e p95 (tracejada)."""
    ax.scatter(
        values,
        [row + j for j in jitter(len(values))],
        s=DOT_SIZE,
        color=theme.series[0],
        alpha=0.55,
        linewidths=0,
        zorder=3,
    )
    stats = summarize(values)
    assert stats is not None
    for value, dash in ((stats.p50, "solid"), (stats.p95, REFERENCE_DASH)):
        ax.plot(
            [value, value],
            [row - 0.32, row + 0.32],
            color=theme.ink,
            lw=LINE_WIDTH if dash == "solid" else REFERENCE_WIDTH,
            linestyle=dash,
            zorder=4,
        )
    ax.annotate(
        f"p50 {fmt(stats.p50)} · p95 {fmt(stats.p95)} {unit} · n = {stats.n}",
        xy=(1.0, row),
        xycoords=("axes fraction", "data"),
        xytext=(8, 0),
        textcoords="offset points",
        va="center",
        color=theme.ink_secondary,
        fontsize=9,
    )


def fmt(value: float) -> str:
    return f"{value:.0f}" if value >= 10 else f"{value:.1f}".replace(".", ",")


def save(fig: Any, folder: Path, name: str, theme: Theme) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for extension in ("svg", "png"):
        fig.savefig(
            folder / f"{name}.{theme.name}.{extension}",
            dpi=DPI,
            facecolor=theme.surface,
            bbox_inches="tight",
        )
    plt.close(fig)


def figure_t1(samples: dict[str, dict[str, list[float]]], theme: Theme, folder: Path) -> None:
    style(theme)
    panels = (
        (
            "one_way",
            "Latência unidirecional: submissão da jogada → aplicada no adversário",
            "{} → {}",
        ),
        ("rtt", "RTT da jogada: submissão → ACK recebido pelo emissor", "Jogadas {}"),
    )
    fig, axes = plt.subplots(2, 1, figsize=(8.2, 4.2), sharex=True, gridspec_kw={"hspace": 0.55})
    top = max(max(v) for metric in samples.values() for v in metric.values())
    for ax, (metric, title, label) in zip(axes, panels, strict=True):
        senders = ("earth", "moon")
        for row, sender in enumerate(senders):
            strip(ax, row, samples[metric][sender], theme, "ms")
        other = {"earth": "moon", "moon": "earth"}
        ax.set_yticks(
            range(len(senders)),
            [
                label.format(NODE_LABEL[s], NODE_LABEL[other[s]])
                if metric == "one_way"
                else label.format("da " + NODE_LABEL[s])
                for s in senders
            ],
        )
        ax.set_ylim(len(senders) - 0.5, -0.5)
        ax.set_title(title, pad=8)
        ax.tick_params(axis="y", length=0)
        ax.set_xlim(0, top * 1.05)
    axes[-1].set_xlabel("milissegundos (camada da aplicação, mesmo relógio)")
    fig.text(
        0.0,
        -0.06,
        "Cada ponto é uma jogada. Traço contínuo: p50; tracejado: p95.",
        color=theme.ink_secondary,
        fontsize=8.5,
    )
    save(fig, folder, "t1-latencia", theme)


def figure_t2(retention: dict[int, dict[str, list[float]]], theme: Theme, folder: Path) -> None:
    style(theme)
    holds = list(retention)
    fig, (left, right) = plt.subplots(2, 1, figsize=(8.2, 4.6), gridspec_kw={"hspace": 0.95})
    for row, hold in enumerate(holds):
        series = retention[hold]
        strip(left, row, [v / MS_PER_S for v in series["relay_retention_ms"]], theme, "s")
        left.plot(
            [hold, hold],
            [row - 0.4, row + 0.4],
            color=theme.ink_secondary,
            lw=REFERENCE_WIDTH,
            linestyle=REFERENCE_DASH,
            zorder=2,
        )
        strip(right, row, series["forwarded_after_open_ms"], theme, "ms")
    for ax in (left, right):
        ax.set_yticks(range(len(holds)), [f"Isolamento {hold} s" for hold in holds])
        ax.set_ylim(len(holds) - 0.5, -0.5)
        ax.tick_params(axis="y", length=0)
    left.set_xlim(0, max(holds) * 1.12)
    left.set_title("Tempo da jogada no relay (log do BPA)", pad=8)
    left.set_xlabel("segundos · tracejado cinzento: isolamento programado")
    right.set_xlim(left=0)
    right.set_title("Reencaminhamento após pedir a abertura", pad=8)
    right.set_xlabel("milissegundos (inclui contact.sh e a cadência de 1 s do BPA)")
    save(fig, folder, "t2-retencao", theme)


def figure_bytes(medians: dict[str, dict[str, float]], theme: Theme, folder: Path) -> None:
    style(theme)
    kinds = [k for k in MESSAGE_LABEL if k in medians]
    layers = (
        ("JSON da aplicação (payload)", lambda m: m["json"]),
        ("BPv7: blocos, CBOR e CRC", lambda m: m["bundle"] - m["json"]),
        ("TCPCLv4: cabeçalho XFER_SEGMENT", lambda m: m["tcpcl"] - m["bundle"]),
    )
    fig, ax = plt.subplots(figsize=(8.2, 0.62 * len(kinds) + 1.3))
    for row, kind in enumerate(kinds):
        left = 0.0
        for (name, part), color in zip(layers, theme.series, strict=True):
            width = part(medians[kind])
            ax.barh(
                row,
                width,
                left=left,
                height=BAR_HEIGHT,
                color=color,
                edgecolor=theme.surface,
                linewidth=2,
                label=name if row == 0 else None,
                zorder=3,
            )
            left += width
        ax.annotate(
            f"{left:.0f} B",
            xy=(left, row),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            color=theme.ink,
            fontsize=9.5,
        )
    ax.set_yticks(range(len(kinds)), [MESSAGE_LABEL[k] for k in kinds])
    ax.set_ylim(len(kinds) - 0.5, -0.9)
    ax.tick_params(axis="y", length=0)
    ax.set_xlim(0, max(medians[k]["tcpcl"] for k in kinds) * 1.12)
    ax.set_xlabel(
        "bytes (medianas, salto Terra → relay; o salto seguinte tem +1 B do Previous Node Block)"
    )
    ax.set_title("Bytes por camada de cada mensagem", pad=26)
    ax.legend(
        ncols=3,
        loc="lower left",
        bbox_to_anchor=(0, 1.0),
        fontsize=8.5,
        handlelength=1.2,
        labelcolor=theme.ink_secondary,
    )
    save(fig, folder, "bytes-camadas", theme)


# ----- tabelas ------------------------------------------------------------------------


def table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def num(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def report(ev: Evidence, metrics: dict[str, Any]) -> str:
    parts = [
        f"# Campanha {ev.run_id}",
        "",
        f"Condição `{ev.summary['condition']}`; "
        f"commit `{ev.summary['versions']['git_commit'][:7]}`; "
        f"{ev.summary['planned_per_condition']} repetições planeadas por condição. "
        "Gerado por `experiments/analyze.py` a partir de `evidence/app/" + ev.run_id + "`.",
        "",
        "## Resultado por condição",
        "",
        table(
            ["Condição", "Concluídas / executadas"],
            [[k, v] for k, v in ev.summary["passed"].items()],
        ),
        "",
        "## Entregas",
        "",
        table(
            [
                "Condição",
                "Jogadas aplicadas / submetidas",
                "Bundles entregues / submetidos",
                "Expirados (BPA)",
                "Pendentes",
            ],
            [
                [
                    k,
                    f"{v['jogadas_aplicadas']}/{v['jogadas_submetidas']}",
                    f"{v['bundles_entregues']}/{v['bundles_submetidos']}",
                    v["bundles_expirados"],
                    v["bundles_pendentes"],
                ]
                for k, v in metrics["entregas"].items()
            ],
        ),
        "",
        "## T1: latência (ms, camada da aplicação)",
        "",
        table(
            ["Métrica", "Emissor", "n", "p50", "p95", "média", "mín.", "máx."],
            [
                [
                    metric,
                    NODE_LABEL[sender],
                    s["n"],
                    num(s["p50"]),
                    num(s["p95"]),
                    num(s["mean"]),
                    num(s["min"]),
                    num(s["max"]),
                ]
                for metric, by_sender in metrics["t1_ms"].items()
                for sender, s in by_sender.items()
            ],
        ),
        "",
        "## T2: retenção no relay",
        "",
        table(
            [
                "Isolamento",
                "n",
                "Retenção p50 (s)",
                "Retenção máx. (s)",
                "Contacto fechado p50 (s)",
                "Após abrir p50 / p95 (ms)",
                "Tentativas falhadas p50",
            ],
            [
                [
                    f"{hold} s",
                    s["relay_retention_ms"]["n"],
                    num(s["relay_retention_ms"]["p50"] / MS_PER_S, 2),
                    num(s["relay_retention_ms"]["max"] / MS_PER_S, 2),
                    num(s["sat_moon_closed_ms"]["p50"] / MS_PER_S, 2),
                    "{p50:.0f} / {p95:.0f}".format(**s["forwarded_after_open_ms"]),
                    f"{s['relay_failed_attempts']['p50']:.0f}",
                ]
                for hold, s in metrics["t2"].items()
            ],
        ),
        "",
        "## Bytes por camada (medianas, salto Terra → relay)",
        "",
        table(
            [
                "Mensagem",
                "n",
                "JSON",
                "Bloco primário",
                "Blocos de extensão",
                "Bloco de payload",
                "Bundle CBOR",
                "TCPCL (XFER_SEGMENT)",
            ],
            [
                [
                    MESSAGE_LABEL[k],
                    int(m["n"]),
                    f"{m['json']:.0f}",
                    f"{m['primary_block']:.0f}",
                    f"{m['extension_blocks']:.0f}",
                    f"{m['payload_block']:.0f}",
                    f"{m['bundle']:.0f}",
                    f"{m['tcpcl']:.0f}",
                ]
                for k, m in metrics["bytes"].items()
            ],
        ),
        "",
        (
            f"O bundle soma os blocos mais {CBOR_ARRAY_DELIMITERS} B dos delimitadores "
            "do array CBOR. TCP/IP e o XFER_ACK de volta não estão incluídos."
        ),
        "",
        "## T3 e T4",
        "",
        table(
            ["Teste", "Repetição", "Passou", "Evidência"],
            [
                [
                    r["test"],
                    r["repetition"],
                    "sim" if r["passed"] else f"não ({r['error']})",
                    evidence_note(r),
                ]
                for r in ev.results
                if r["test"] in ("T3", "T4a", "T4b", "T4c")
            ],
        ),
        "",
    ]
    return "\n".join(parts)


def evidence_note(result: dict[str, Any]) -> str:
    c = result["checks"]
    if result["test"] == "T3":
        expired_at = c.get("expiry_logged", "?")[11:23]
        attempts = c.get("relay_failed_attempts", "?")
        return f"expirou no relay às {expired_at}; {attempts} tentativas; reenvio aplicado uma vez"
    if result["test"] == "T4a":
        bundles = len(c.get("bundles", []))
        return f"{bundles} bundles, duplicados detetados: {c.get('duplicates_detected', '?')}"
    if result["test"] == "T4b":
        return f"ACK implícitos: {c.get('implicit_acks', '?')}"
    if result["test"] == "T4c":
        return f"rejeições: {c.get('rejections', '?')}"
    return ""


# ----- principal -----------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    ev = Evidence.load(args.run_id)

    latency = t1_latency(ev)
    retention = t2_retention(ev)
    measured = bytes_per_layer(ev, LAB_ADDRESSES)
    medians = median_bytes(measured, FIRST_HOP)
    growth = hop_growth(measured)
    metrics = {
        "run_id": ev.run_id,
        "condition": ev.summary["condition"],
        "passed": ev.summary["passed"],
        "entregas": delivery(ev),
        "t1_ms": {
            metric: {sender: asdict(summarize(v)) for sender, v in sorted(by_sender.items())}
            for metric, by_sender in latency.items()
        },
        "t1_ms_total": {
            metric: asdict(summarize(v for values in by_sender.values() for v in values))
            for metric, by_sender in latency.items()
        },
        "t2": {
            hold: {name: asdict(summarize(values)) for name, values in series.items()}
            for hold, series in retention.items()
        },
        "bytes": {k: medians[k] for k in MESSAGE_LABEL if k in medians},
        "segundo_salto_menos_primeiro_bytes": growth,
        "percentis": "statistics.quantiles(method='inclusive'), interpolação linear",
    }
    results = RESULTS / ev.run_id
    results.mkdir(parents=True, exist_ok=True)
    (results / "metrics.json").write_text(
        json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (results / "resumo.md").write_text(report(ev, metrics), encoding="utf-8")

    figures = FIGURES / ev.run_id
    for theme in (LIGHT, DARK):
        figure_t1(latency, theme, figures)
        figure_t2(retention, theme, figures)
        figure_bytes(metrics["bytes"], theme, figures)
    print(f"{results / 'resumo.md'}\n{figures}")


if __name__ == "__main__":
    main()
