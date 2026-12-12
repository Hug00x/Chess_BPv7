"""Arranque do backend: ``python -m dtn_chess`` (configuração por variáveis de ambiente)."""

from __future__ import annotations

import logging

import uvicorn

from dtn_chess.api.app import create_app
from dtn_chess.settings import Settings

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


# O httpx regista cada pedido em INFO; a observação do armazenamento faz 4 por segundo.
QUIET_LOGGERS = ("httpx", "httpcore")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    settings = Settings.from_environment()
    uvicorn.run(
        create_app(settings),
        host=settings.app_host,
        port=settings.app_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
