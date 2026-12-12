"""Adaptador para o BPA dtn7-rs local (revisão dc26e2ad, API confirmada no código-fonte).

Duas ligações WebSocket a ``/ws``, cada uma no seu modo:

- envio: modo ``/json``. O BPA constrói o bundle (Primary Block com CRC-32C,
  Payload Block) a partir de ``{src, dst, delivery_notification, lifetime, data}``
  e responde ``200 Sent bundle <id> with <n> bytes``. A resposta só confirma a
  submissão local;
- receção: modo ``/bundle`` com ``/subscribe <eid>``. O BPA entrega o bundle
  completo em CBOR (``Bundle::to_cbor``), com todos os blocos canónicos.

Um único consumidor por endpoint: só a ligação de receção subscreve.
Leitura de estado por HTTP: ``/status/store`` e ``/download?<bundle-id>``.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

import httpx
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from dtn_chess.bp.codec import BundleDecodeError, decode_bundle
from dtn_chess.bp.identity import BundleId
from dtn_chess.bp.ports import (
    BpaRejectedError,
    BpaUnavailableError,
    Delivery,
    DeliveryHandler,
    StoredBundle,
    SubmissionReceipt,
)

LOGGER = logging.getLogger(__name__)

JSON_MODE_COMMAND = "/json"
JSON_MODE_REPLY = "200 tx mode: JSON"
BUNDLE_MODE_COMMAND = "/bundle"
BUNDLE_MODE_REPLY = "200 tx mode: bundle"
SUBSCRIBE_COMMAND = "/subscribe"
SUBSCRIBE_REPLY = "200 subscribed"
SENT_REPLY_PATTERN = re.compile(r"200 Sent bundle (\S+) with (\d+) bytes")
STORE_ENTRY_SEPARATOR = " {"
STORE_CONSTRAINTS_END = "}"
STORE_CONSTRAINT_SEPARATOR = ", "

# O BPA aceita frames até 128 MiB; as mensagens do jogo têm centenas de bytes.
MAX_FRAME_BYTES = 1 << 20
DEFAULT_REQUEST_TIMEOUT_S = 5.0
DEFAULT_RECONNECT_DELAY_S = 1.0
# O BPA responde "200 Sent" antes de guardar o bundle (tarefa assíncrona):
# a leitura do armazenamento local tenta algumas vezes, com intervalo curto.
CAPTURE_ATTEMPTS = 5
CAPTURE_RETRY_DELAY_S = 0.01
HTTP_OK = 200
HTTP_NOT_FOUND = 404
HTTP_BAD_REQUEST = 400

TRANSPORT_ERRORS = (OSError, TimeoutError, ConnectionClosed, InvalidHandshake, InvalidURI)


@dataclass(frozen=True)
class ConnectionChange:
    channel: str
    connected: bool
    error: str | None = None


ConnectionListener = Callable[[ConnectionChange], None]
SENDER_CHANNEL = "sender"
RECEIVER_CHANNEL = "receiver"


class Dtn7Adapter:
    def __init__(
        self,
        *,
        http_url: str,
        ws_url: str,
        local_eid: str,
        request_timeout_s: float = DEFAULT_REQUEST_TIMEOUT_S,
        reconnect_delay_s: float = DEFAULT_RECONNECT_DELAY_S,
        on_connection_change: ConnectionListener | None = None,
    ) -> None:
        self._ws_url = ws_url
        self._local_eid = local_eid
        self._timeout_s = request_timeout_s
        self._reconnect_delay_s = reconnect_delay_s
        self._listener = on_connection_change or (lambda change: None)
        self._http = httpx.AsyncClient(base_url=http_url, timeout=request_timeout_s)
        self._send_lock = asyncio.Lock()
        self._sender: ClientConnection | None = None

    async def close(self) -> None:
        await self._drop_sender(error=None)
        await self._http.aclose()

    # ----- envio ----------------------------------------------------------

    async def submit(self, destination: str, payload: bytes, lifetime_ms: int) -> SubmissionReceipt:
        request = json.dumps(
            {
                "src": self._local_eid,
                "dst": destination,
                "delivery_notification": False,
                "lifetime": lifetime_ms,
                "data": base64.b64encode(payload).decode("ascii"),
            }
        ).encode("utf-8")
        async with self._send_lock:
            sender = await self._connected_sender()
            try:
                # O BPA espera um frame BINÁRIO com o objeto JSON em UTF-8.
                await sender.send(request)
                reply = await asyncio.wait_for(sender.recv(), self._timeout_s)
            except TRANSPORT_ERRORS as error:
                # Fechar evita que uma resposta tardia seja confundida com a próxima.
                await self._drop_sender(error=str(error) or type(error).__name__)
                raise BpaUnavailableError(
                    f"Sem resposta do BPA local ao enviar: {error!r}"
                ) from error
        if not isinstance(reply, str):
            raise BpaRejectedError("Resposta binária inesperada à submissão")
        match = SENT_REPLY_PATTERN.fullmatch(reply.strip())
        if match is None:
            raise BpaRejectedError(f"Submissão recusada pelo BPA: {reply.strip()}")
        return SubmissionReceipt(bundle_id=BundleId.parse(match[1]), payload_bytes=int(match[2]))

    async def _connected_sender(self) -> ClientConnection:
        if self._sender is not None:
            return self._sender
        try:
            connection = await connect(
                self._ws_url, max_size=MAX_FRAME_BYTES, open_timeout=self._timeout_s
            )
            await _command(connection, JSON_MODE_COMMAND, JSON_MODE_REPLY, self._timeout_s)
        except TRANSPORT_ERRORS as error:
            self._listener(
                ConnectionChange(SENDER_CHANNEL, False, str(error) or type(error).__name__)
            )
            raise BpaUnavailableError(f"BPA local indisponível: {error!r}") from error
        self._sender = connection
        self._listener(ConnectionChange(SENDER_CHANNEL, True))
        return connection

    async def _drop_sender(self, *, error: str | None) -> None:
        if self._sender is None:
            return
        connection, self._sender = self._sender, None
        await connection.close()
        self._listener(ConnectionChange(SENDER_CHANNEL, False, error))

    # ----- receção --------------------------------------------------------

    async def run_receiver(self, handler: DeliveryHandler, stop: asyncio.Event) -> None:
        """Mantém a subscrição ativa; reconecta se o BPA reiniciar ou a ligação cair."""
        while not stop.is_set():
            try:
                async with connect(
                    self._ws_url, max_size=MAX_FRAME_BYTES, open_timeout=self._timeout_s
                ) as connection:
                    await _command(
                        connection, BUNDLE_MODE_COMMAND, BUNDLE_MODE_REPLY, self._timeout_s
                    )
                    await _command(
                        connection,
                        f"{SUBSCRIBE_COMMAND} {self._local_eid}",
                        SUBSCRIBE_REPLY,
                        self._timeout_s,
                    )
                    self._listener(ConnectionChange(RECEIVER_CHANNEL, True))
                    await self._receive_until_closed(connection, handler, stop)
            except (*TRANSPORT_ERRORS, BpaRejectedError) as error:
                self._listener(
                    ConnectionChange(RECEIVER_CHANNEL, False, str(error) or type(error).__name__)
                )
            if not stop.is_set():
                await _sleep_or_stop(stop, self._reconnect_delay_s)

    async def _receive_until_closed(
        self, connection: ClientConnection, handler: DeliveryHandler, stop: asyncio.Event
    ) -> None:
        receiving = asyncio.ensure_future(connection.recv())
        stopping = asyncio.ensure_future(stop.wait())
        try:
            while True:
                done, _ = await asyncio.wait(
                    {receiving, stopping}, return_when=asyncio.FIRST_COMPLETED
                )
                if stopping in done:
                    return
                frame = receiving.result()
                receiving = asyncio.ensure_future(connection.recv())
                if isinstance(frame, str):
                    LOGGER.info("Mensagem de texto do BPA ignorada: %s", frame)
                    continue
                delivery = _delivery_from_bundle(frame)
                if delivery is None:
                    continue
                try:
                    await handler(delivery)
                except Exception:
                    # Um erro no processamento de uma entrega não pode parar a subscrição.
                    LOGGER.exception("Falha ao processar o bundle %s", delivery.bundle_id)
        finally:
            for task in (receiving, stopping):
                task.cancel()

    # ----- estado do BPA local ----------------------------------------------

    async def capture(self, bundle_id: str) -> bytes | None:
        for attempt in range(CAPTURE_ATTEMPTS):
            response = await self._get(f"/download?{bundle_id}")
            if response.status_code == HTTP_OK:
                return response.content
            if response.status_code not in (HTTP_NOT_FOUND, HTTP_BAD_REQUEST):
                raise BpaRejectedError(f"/download respondeu {response.status_code}")
            if attempt + 1 < CAPTURE_ATTEMPTS:
                await asyncio.sleep(CAPTURE_RETRY_DELAY_S)
        return None

    async def stored_bundles(self) -> list[StoredBundle]:
        response = await self._get("/status/store")
        if response.status_code != HTTP_OK:
            raise BpaRejectedError(f"/status/store respondeu {response.status_code}")
        entries = (parse_store_entry(entry) for entry in response.json())
        return [entry for entry in entries if entry.held]

    async def node_id(self) -> str:
        response = await self._get("/status/nodeid")
        return response.text.strip()

    async def _get(self, path: str) -> httpx.Response:
        try:
            return await self._http.get(path)
        except httpx.HTTPError as error:
            raise BpaUnavailableError(f"BPA local indisponível ({path}): {error!r}") from error


async def _command(
    connection: ClientConnection, command: str, expected_reply: str, timeout_s: float
) -> None:
    await connection.send(command)
    reply = await asyncio.wait_for(connection.recv(), timeout_s)
    if not isinstance(reply, str) or reply.strip() != expected_reply:
        raise BpaRejectedError(f"{command!r} recusado: {reply!r}")


def _delivery_from_bundle(cbor: bytes) -> Delivery | None:
    try:
        decoded = decode_bundle(cbor)
    except BundleDecodeError as error:
        LOGGER.error("Bundle entregue pelo BPA não descodificável: %s", error)
        return None
    if decoded.payload is None:
        return None
    return Delivery(
        bundle_id=BundleId(decoded.source, decoded.creation_dtn_ms, decoded.creation_sequence),
        source=decoded.source,
        destination=decoded.destination,
        lifetime_ms=decoded.lifetime_ms,
        payload=decoded.payload,
        cbor=cbor,
    )


def parse_store_entry(entry: str) -> StoredBundle:
    """Formato do dtn7-rs: ``<bundle-id> {Constraint, ...}`` (Display de BundlePack)."""
    bundle_id, separator, constraints = entry.rpartition(STORE_ENTRY_SEPARATOR)
    if not separator or not constraints.endswith(STORE_CONSTRAINTS_END):
        return StoredBundle(bundle_id=entry.strip(), constraints=frozenset())
    names = constraints[: -len(STORE_CONSTRAINTS_END)]
    return StoredBundle(
        bundle_id=bundle_id,
        constraints=frozenset(name for name in names.split(STORE_CONSTRAINT_SEPARATOR) if name),
    )


async def _sleep_or_stop(stop: asyncio.Event, delay_s: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), delay_s)
    except TimeoutError:
        return
