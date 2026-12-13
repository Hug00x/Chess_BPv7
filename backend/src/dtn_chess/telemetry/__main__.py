"""``python -m dtn_chess.telemetry``: observador do laboratório local (no host)."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import uvicorn

from dtn_chess.game.clock import SystemClock
from dtn_chess.telemetry.app import create_telemetry_app
from dtn_chess.telemetry.lab import DockerLab
from dtn_chess.telemetry.observer import LabObserver

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8090
# Raiz do repositório quando executado a partir do código-fonte (backend/src/...).
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PLAYER_UI_PORTS = (8001, 8002)
DEFAULT_ORIGINS = [
    f"http://{host}:{port}" for host in ("127.0.0.1", "localhost") for port in PLAYER_UI_PORTS
]
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--lab-root", type=Path, default=REPOSITORY_ROOT)
    parser.add_argument(
        "--compose-file",
        action="append",
        type=Path,
        help="ficheiros Compose do laboratório (por omissão infra/compose.local.yml)",
    )
    parser.add_argument("--allow-origin", action="append", help="origem autorizada (repetível)")
    parser.add_argument(
        "--contact-script",
        type=Path,
        help="script que abre e fecha os contactos (por omissão infra/contact.sh)",
    )
    parser.add_argument(
        "--read-only", action="store_true", help="desativa o controlo dos contactos"
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    compose_files = args.compose_file or [args.lab_root / "infra/compose.local.yml"]
    contact_script = args.contact_script or args.lab_root / "infra/contact.sh"
    lab = DockerLab(compose_files=compose_files, contact_script=contact_script)
    observer = LabObserver(lab, SystemClock(), contact_control=not args.read_only)
    app = create_telemetry_app(observer, args.allow_origin or DEFAULT_ORIGINS)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
