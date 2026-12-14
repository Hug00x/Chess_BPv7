#!/usr/bin/env python3
"""Confirma envio WS/HTTP e receção WS, num endpoint separado do jogo e dos testes."""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ["docker", "compose", "-f", str(ROOT / "infra/compose.local.yml")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="api-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    args = parser.parse_args()
    if not args.run_id.replace("-", "").replace("_", "").isalnum():
        parser.error("Identificador simples requerido")
    output = ROOT / "evidence/2-api-bpa" / args.run_id
    output.mkdir(parents=True, exist_ok=False)
    log = (output / "commands.log").open("w", encoding="utf-8")
    results = []

    def command(parts):
        log.write(json.dumps(parts) + "\n")
        log.flush()
        result = subprocess.run(parts, cwd=ROOT, capture_output=True, text=True, timeout=30)
        log.write(result.stdout + result.stderr + f"\nexit_code={result.returncode}\n")
        log.flush()
        result.check_returncode()
        return result.stdout.strip()

    def probe(node, *parts):
        return COMPOSE + ["exec", "-T", node, "python3", "/experiments/bp_probe.py", *parts]

    try:
        command(COMPOSE + ["up", "-d", "--no-build", "--wait"])
        command(["bash", str(ROOT / "infra/contact.sh"), "restore"])
        for node in ("earth", "moon"):
            command(COMPOSE + ["exec", "-T", node, "curl", "--fail", "--silent", "http://127.0.0.1:3000/register?apicheck"])
        for method, source, target in (("websocket", "earth", "moon"), ("http", "moon", "earth")):
            payload = json.dumps({"type": "api_probe", "run_id": args.run_id, "method": method})
            receive_cmd = probe(target, "ws-receive", "--endpoint", "apicheck", "--timeout", "25")
            log.write(json.dumps(receive_cmd) + "\n")
            log.flush()
            receiver = subprocess.Popen(receive_cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                if method == "websocket":
                    sent = json.loads(command(probe(source, "send", "--endpoint", "apicheck", "--destination", f"dtn://{target}/apicheck", "--payload", payload)))
                else:
                    response = command(COMPOSE + ["exec", "-T", source, "curl", "--fail", "--silent", "--data-binary", payload, f"http://127.0.0.1:3000/send?dst=dtn://{target}/apicheck&lifetime=60s"])
                    sent = {"response": response}
                stdout, stderr = receiver.communicate(timeout=30)
                log.write(stdout + stderr + f"\nreceiver_exit={receiver.returncode}\n")
                if receiver.returncode:
                    raise RuntimeError(stderr)
                received = json.loads(stdout)
                if received["payload"] != payload or received["dst"] != f"dtn://{target}/apicheck":
                    raise AssertionError(received)
                expected_src = f"dtn://{source}/apicheck" if method == "websocket" else f"dtn://{source}/"
                if received["src"] != expected_src:
                    raise AssertionError(received)
                if method == "websocket" and sent["bundle_id"] != received["bid"]:
                    raise AssertionError("ID de envio e receção diferente")
                results.append({"method": method, "passed": True, "sent": sent, "received": received})
            finally:
                if receiver.poll() is None:
                    receiver.terminate()
                    receiver.wait(timeout=5)
    except Exception as exc:
        results.append({"passed": False, "error": str(exc)})
        raise
    finally:
        (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        log.close()
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

