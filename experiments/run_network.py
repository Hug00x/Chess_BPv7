#!/usr/bin/env python3
"""T1/T2/T3 de transporte BPv7 num host. Não valida o jogo nem o ACK."""
import argparse
import csv
import hashlib
import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ["docker", "compose", "-f", str(ROOT / "infra/compose.local.yml")]
FIELDS = "experiment_id run_id params game_id move_id bundle_id msg_type node event ts size_bytes final_state reason observer_elapsed_s evidence_file".split()


def utc():
    return datetime.now(timezone.utc).isoformat()


class Run:
    def __init__(self, args):
        self.args = args
        self.output = ROOT / "evidence/1-transporte" / args.run_id
        self.output.mkdir(parents=True, exist_ok=False)
        self.container_dir = "/evidence/1-transporte/" + args.run_id
        self.start = time.monotonic()
        self.rows = []
        self.results = []
        self.command_log = (self.output / "commands.log").open("w", encoding="utf-8")
        self.capture = None
        self.capture_log = None

    def command(self, command, timeout=30, check=True):
        self.command_log.write(f"\n{utc()} {json.dumps(command, ensure_ascii=False)}\n")
        self.command_log.flush()
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        self.command_log.write(result.stdout + result.stderr + f"\nexit_code={result.returncode}\n")
        self.command_log.flush()
        if check and result.returncode:
            raise RuntimeError(f"Comando falhou ({result.returncode}): {command!r}\n{result.stderr}")
        return result.stdout.strip()

    def probe(self, node, *args):
        return json.loads(self.command(COMPOSE + ["exec", "-T", node, "python3", "/experiments/bp_probe.py", *args]))

    def event(self, test, node, event, bid="", size="", state="", reason="", evidence=""):
        self.rows.append(dict(zip(FIELDS, [
            test, self.args.run_id, json.dumps(vars(self.args), sort_keys=True),
            "", "", bid, "probe", node, event, utc(), size, state, reason,
            round(time.monotonic() - self.start, 6), evidence,
        ])))
        print(f"{test}: {node}: {event} {bid}", flush=True)

    def contact(self, action, pair):
        observed = self.command(["bash", str(ROOT / "infra/contact.sh"), action, pair])
        self.event("CONTACT", pair, action, reason=observed)

    def send(self, test, source, target, lifetime=300000):
        payload = json.dumps({"type": "probe", "run_id": self.args.run_id, "test": test, "direction": source + "->" + target})
        result = self.probe(source, "send", "--destination", f"dtn://{target}/lab", "--payload", payload, "--lifetime-ms", str(lifetime))
        self.event(test, source, "submitted_to_local_bpa", result["bundle_id"], result["payload_bytes"], evidence="commands.log")
        return result["bundle_id"], payload

    def receive(self, test, node, bid, payload, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            filename = re.sub(r"[^A-Za-z0-9._-]", "_", test + "-" + node) + ".cbor"
            result = self.probe(node, "receive", "--output", self.container_dir + "/" + filename)
            if result["received"]:
                if result["bundle_id"] != bid or result["payload"] != payload:
                    raise AssertionError(f"Bundle inesperado no endpoint lab: {result!r}")
                if result["version"] != 7 or result["primary_crc_type"] != 2:
                    raise AssertionError(f"Versão/CRC inesperado: {result!r}")
                (self.output / (filename + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                self.event(test, node, "delivered_by_local_bpa", bid, result["size_bytes"], "delivered", evidence=filename)
                return
            time.sleep(0.2)
        raise TimeoutError(f"Bundle não entregue a {node}: {bid}")

    def stored(self, test, node, bid):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if bid in self.probe(node, "status"):
                filename = test + "-" + node + "-stored.cbor"
                self.probe(node, "download", "--bundle-id", bid, "--output", self.container_dir + "/" + filename)
                self.event(test, node, "stored_observed", bid, evidence=filename)
                return
            time.sleep(0.2)
        raise TimeoutError(f"Bundle não observado no armazenamento de {node}: {bid}")

    def not_delivered(self, test, node, bid):
        result = self.probe(node, "receive")
        if result["received"]:
            raise AssertionError(f"Entrega antecipada/inesperada: {result!r}")
        if bid in self.probe(node, "status"):
            raise AssertionError("Bundle já presente no destino")
        self.event(test, node, "not_delivered_at_observation", bid, evidence="commands.log")

    def setup(self):
        self.command(COMPOSE + ["up", "-d", "--no-build", "--wait"], timeout=60)
        self.command(["bash", str(ROOT / "infra/contact.sh"), "restore"])
        (self.output / "compose.resolved.yml").write_text(self.command(COMPOSE + ["config"]), encoding="utf-8")
        for node in ("earth", "relay", "moon"):
            for resource in ("nodeid", "peers", "eids"):
                value = self.probe(node, "status", "--resource", resource)
                (self.output / f"{node}-{resource}.json").write_text(json.dumps(value, indent=2), encoding="utf-8")
        for command, filename in ((["dtnd", "--help"], "dtnd-help.txt"), (["dtnd", "--version"], "dtnd-version.txt"), (["cat", "/usr/local/share/package-versions.txt"], "package-versions.txt")):
            (self.output / filename).write_text(self.command(COMPOSE + ["exec", "-T", "earth", *command]), encoding="utf-8")
        (self.output / "image.json").write_text(self.command(["docker", "image", "inspect", "dtn-chess-bpa:dc26e2ad-crc1", "--format", "{{json .Id}}"]), encoding="utf-8")
        self.capture_log = (self.output / "tcpdump.log").open("w", encoding="utf-8")
        pidfile = "/tmp/dtn-capture-" + self.args.run_id + ".pid"
        script = f"echo $$ > {pidfile}; exec tcpdump -i any -s 0 -U -w {self.container_dir}/relay.pcap tcp port 4556"
        self.capture = subprocess.Popen(COMPOSE + ["exec", "-T", "relay", "sh", "-c", script], cwd=ROOT, stdout=self.capture_log, stderr=self.capture_log)
        time.sleep(1)
        if self.capture.poll() is not None:
            raise RuntimeError("tcpdump não arrancou; consultar tcpdump.log")

    def execute(self):
        # A ligação direta é tentada nos dois sentidos; nenhum deve conseguir TCP.
        for source, address in (("earth", "172.30.72.3"), ("moon", "172.30.71.2")):
            script = "import socket,sys; s=socket.socket(); s.settimeout(2); r=s.connect_ex((sys.argv[1],4556)); print(r); sys.exit(0 if r else 1)"
            rc = self.command(COMPOSE + ["exec", "-T", source, "python3", "-c", script, address])
            self.event("TOPOLOGY", source, "direct_tcp_connection_failed", reason="connect_ex=" + rc)
        directions = () if self.args.only_expiry else (("earth", "moon"), ("moon", "earth"))
        for source, target in directions:
            test = "T1-" + source
            bid, payload = self.send(test, source, target)
            self.receive(test, target, bid, payload)
            self.results.append({"test": test, "passed": True, "scope": "transport"})
        for hold in ([] if self.args.only_expiry else self.args.holds):
            test = "T2-" + str(hold) + "s"
            self.contact("close", "sat-moon")
            self.contact("open", "earth-sat")
            bid, payload = self.send(test, "earth", "moon")
            self.stored(test, "relay", bid)
            self.not_delivered(test, "moon", bid)
            self.contact("close", "earth-sat")
            self.event(test, "relay", "isolation_started", bid)
            time.sleep(hold)
            self.not_delivered(test, "moon", bid)
            self.contact("open", "sat-moon")
            self.receive(test, "moon", bid, payload)
            self.results.append({"test": test, "passed": True, "scope": "transport", "isolation_s": hold})
            self.contact("open", "earth-sat")
        if self.args.expiry:
            test = "T3"
            self.contact("close", "sat-moon")
            bid, _ = self.send(test, "earth", "moon", lifetime=20000)
            self.stored(test, "relay", bid)
            time.sleep(23)
            logs = self.command(COMPOSE + ["logs", "--no-color", "relay"])
            lines = [line for line in logs.splitlines() if bid in line and (
                "lifetime is exceeded" in line.lower() or "expired" in line.lower()
                or "is too old, deleting it" in line.lower()
            )]
            (self.output / "T3-expiry-observed.log").write_text("\n".join(lines), encoding="utf-8")
            if not lines:
                raise AssertionError("Expiração não observada no log; ausência de entrega é insuficiente")
            if bid in self.probe("relay", "status"):
                raise AssertionError("Bundle expirado ainda consta do armazenamento")
            self.event(test, "relay", "expiry_observed_in_bpa_log", bid, state="expired", evidence="T3-expiry-observed.log")
            self.contact("open", "sat-moon")
            time.sleep(2)
            self.not_delivered(test, "moon", bid)
            self.results.append({"test": test, "passed": True, "scope": "transport_only_no_application_resend"})

    def finish(self):
        if self.capture is not None:
            pidfile = "/tmp/dtn-capture-" + self.args.run_id + ".pid"
            self.command(COMPOSE + ["exec", "-T", "relay", "sh", "-c", f'kill -INT "$(cat {pidfile})"'], check=False)
            try:
                self.capture.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.capture.terminate()
            self.capture_log.close()
        self.command(["bash", str(ROOT / "infra/contact.sh"), "restore"], check=False)
        for node in ("earth", "relay", "moon"):
            (self.output / (node + ".log")).write_text(self.command(COMPOSE + ["logs", "--no-color", node], check=False), encoding="utf-8")
        with (self.output / "events.csv").open("w", newline="", encoding="utf-8") as out:
            writer = csv.DictWriter(out, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)
        (self.output / "summary.json").write_text(json.dumps({
            "run_id": self.args.run_id, "parameters": vars(self.args), "host_count": 1,
            "results": self.results, "application_validated": False,
            "timing": "observer_monotonic_includes_docker_exec_and_polling",
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        self.command_log.close()
        hashes = [hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name for path in sorted(self.output.iterdir()) if path.is_file()]
        (self.output / "SHA256SUMS").write_text("\n".join(hashes) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="network-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    parser.add_argument("--holds", type=int, nargs="+", default=[10, 60])
    parser.add_argument("--expiry", action="store_true")
    parser.add_argument("--only-expiry", action="store_true", help="Executar apenas a verificação de topologia e T3")
    args = parser.parse_args()
    if args.only_expiry:
        args.expiry = True
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id) or any(hold < 1 or hold > 120 for hold in args.holds):
        parser.error("run-id deve ser simples; isolamento entre 1 e 120 segundos")
    run = Run(args)
    try:
        run.setup()
        run.execute()
    except Exception as exc:
        run.results.append({"passed": False, "error": str(exc)})
        raise
    finally:
        run.finish()
    print("Evidências: " + str(run.output))


if __name__ == "__main__":
    main()

