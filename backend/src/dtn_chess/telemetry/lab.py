"""Acesso aos contentores do laboratório através da CLI do Docker.

Só lê: logs, ``/status/store`` e ``/download`` de cada BPA (dentro do contentor,
via ``docker exec``), o tráfego TCPCL visto pelo ``tcpdump`` do relay e o estado
dos contactos através de ``infra/contact.sh``. A única escrita possível é abrir
ou fechar um contacto emulado, delegada no mesmo script usado pelas experiências.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from dtn_chess.bp.dtn7 import parse_store_entry
from dtn_chess.bp.ports import StoredBundle

BPA_LOCAL_URL = "http://127.0.0.1:3000"
CURL_TIMEOUT_S = 2
COMMAND_TIMEOUT_S = 10.0
CONTACT_TIMEOUT_S = 30.0
CAPTURE_CHUNK_BYTES = 64 * 1024
CAPTURE_CLOSE_TIMEOUT_S = 3.0
# O tcpdump pode estar confinado pelo perfil AppArmor do anfitrião
# (usr.bin.tcpdump), que recusa sinais vindos de fora: não se consegue matá-lo.
# Por isso escreve para um «cat» e o guarda espera pelo fim do stdin do
# ``docker exec``; quando a telemetria fecha o stdin, o guarda mata o «cat» e o
# tcpdump termina sozinho no pacote seguinte (SIGPIPE), sem ficar órfão.
CAPTURE_SCRIPT = (
    'exec 3<&0 </dev/null; tcpdump -i any -U -s 0 -w - "tcp port $1" 2>/dev/null | cat & '
    "read _ <&3; kill $!"
)


class LabError(RuntimeError):
    """Falha ao falar com o Docker ou com um contentor do laboratório."""


class ContactPair(StrEnum):
    EARTH_SAT = "earth-sat"
    SAT_MOON = "sat-moon"


class ContactAction(StrEnum):
    OPEN = "open"
    CLOSE = "close"


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: bytes
    stderr: bytes


class DockerLab:
    def __init__(self, *, compose_files: list[Path], contact_script: Path) -> None:
        self._compose = ["docker", "compose"]
        for path in compose_files:
            self._compose += ["-f", str(path)]
        self._contact_script = contact_script

    async def containers(self) -> dict[str, str]:
        """Serviço do Compose -> ID do contentor em execução."""
        result = await _run([*self._compose, "ps", "--format", "json"], COMMAND_TIMEOUT_S)
        if result.returncode:
            raise LabError(result.stderr.decode(errors="replace").strip())
        return {
            entry["Service"]: entry["ID"]
            for entry in _json_entries(result.stdout.decode())
            if entry.get("State") == "running"
        }

    async def follow_logs(self, container: str) -> AsyncIterator[str]:
        """Linhas novas do log do contentor (stdout e stderr), até o processo terminar."""
        process = await asyncio.create_subprocess_exec(
            "docker",
            "logs",
            "--follow",
            "--tail",
            "0",
            container,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        if process.stdout is None:
            raise LabError("docker logs sem stdout")
        try:
            async for raw in process.stdout:
                yield raw.decode("utf-8", errors="replace")
        finally:
            if process.returncode is None:
                process.terminate()
                await process.wait()

    async def addresses(self, containers: dict[str, str]) -> dict[str, str]:
        """Endereço IPv4 de cada contentor, em cada rede -> serviço do Compose."""
        services = list(containers)
        command = [
            "docker",
            "inspect",
            "--format",
            "{{json .NetworkSettings.Networks}}",
            *(containers[service] for service in services),
        ]
        result = await _run(command, COMMAND_TIMEOUT_S)
        if result.returncode:
            raise LabError(result.stderr.decode(errors="replace").strip())
        lines = result.stdout.decode().splitlines()
        return {
            network["IPAddress"]: service
            for service, line in zip(services, lines, strict=True)
            for network in json.loads(line).values()
            if network.get("IPAddress")
        }

    async def capture(self, container: str, port: int) -> AsyncIterator[bytes]:
        """pcap em bruto (``tcpdump -w -``) do tráfego TCP na porta, visto no contentor."""
        process = await asyncio.create_subprocess_exec(
            "docker",
            "exec",
            "--interactive",
            container,
            "sh",
            "-c",
            CAPTURE_SCRIPT,
            "capture",
            str(port),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        if process.stdout is None or process.stdin is None:
            raise LabError("docker exec sem stdin/stdout")
        try:
            while chunk := await process.stdout.read(CAPTURE_CHUNK_BYTES):
                yield chunk
        finally:
            process.stdin.close()  # fim do stdin: o guarda no contentor desliga o tcpdump
            try:
                await asyncio.wait_for(process.wait(), CAPTURE_CLOSE_TIMEOUT_S)
            except TimeoutError:
                process.terminate()
                await process.wait()

    async def store(self, container: str) -> list[StoredBundle]:
        """Bundles de facto armazenados (sem as lápides ``Deleted``)."""
        body = await self._bpa_get(container, "/status/store")
        try:
            entries = json.loads(body)
        except json.JSONDecodeError as error:
            raise LabError(f"Resposta inválida de /status/store: {error}") from error
        parsed = (parse_store_entry(entry) for entry in entries)
        return [entry for entry in parsed if entry.held]

    async def download(self, container: str, bundle_id: str) -> bytes | None:
        """CBOR do bundle armazenado (``to_cbor`` do dtn7-rs) ou ``None`` se já saiu."""
        try:
            return await self._bpa_get(container, f"/download?{bundle_id}")
        except LabError:
            return None

    async def contacts(self) -> dict[str, str]:
        result = await _run(["bash", str(self._contact_script), "status"], CONTACT_TIMEOUT_S)
        if result.returncode:
            raise LabError(result.stderr.decode(errors="replace").strip())
        return json.loads(result.stdout)

    async def set_contact(self, pair: ContactPair, action: ContactAction) -> str:
        result = await _run(
            ["bash", str(self._contact_script), action.value, pair.value], CONTACT_TIMEOUT_S
        )
        if result.returncode:
            raise LabError(result.stderr.decode(errors="replace").strip())
        return result.stdout.decode().strip()

    async def _bpa_get(self, container: str, path: str) -> bytes:
        command = [
            "docker",
            "exec",
            container,
            "curl",
            "--fail",
            "--silent",
            "--max-time",
            str(CURL_TIMEOUT_S),
            BPA_LOCAL_URL + path,
        ]
        result = await _run(command, COMMAND_TIMEOUT_S)
        if result.returncode:
            raise LabError(f"GET {path} falhou em {container} (código {result.returncode})")
        return result.stdout


async def _run(command: list[str], timeout_s: float) -> CommandResult:
    process = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout_s)
    except TimeoutError as error:
        process.kill()
        await process.wait()
        raise LabError(f"Comando excedeu {timeout_s} s: {' '.join(command[:4])}") from error
    return CommandResult(process.returncode or 0, stdout, stderr)


def _json_entries(text: str) -> list[dict[str, str]]:
    """``docker compose ps --format json`` devolve uma lista ou um objeto por linha."""
    text = text.strip()
    if not text:
        return []
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]
