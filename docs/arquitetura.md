# Arquitetura da aplicação de xadrez sobre BPv7

## O que é real e o que é emulado

| Parte | Real ou emulado | Como |
| --- | --- | --- |
| Bundles BPv7 (RFC 9171) | **Real** | Criados, encaminhados e entregues pelo dtn7-rs (`dtnd`, commit `dc26e2ad`). A aplicação entrega o payload ao BPA local e recebe-o do BPA; não fabrica o transporte. |
| Codificação CBOR, blocos, CRC-32C | **Real** | Gerados pelo dtn7-rs. O backend descodifica-os de forma independente (`bp/codec.py`) e recalcula cada CRC. |
| Convergence layer TCPCLv4 (RFC 9174) | **Real** | Sessões TCP entre BPAs na porta 4556. A telemetria reconstrói os bundles a partir do `tcpdump` no relay (`bp/wire.py`) e os bytes coincidem com os entregues no destino. |
| Store-carry-forward no relay | **Real** | É o armazenamento do `dtnd` do relay (`/status/store`), com expiração pelo janitor do próprio BPA. |
| Intermitência dos contactos | **Emulada** | `iptables` dentro dos contentores (`infra/contact.sh`): fechar um contacto rejeita o TCP/4556 entre os dois pares. Não há órbitas nem atraso de propagação. |
| Três nós | Real (processos) | Três `dtnd` em contentores separados, em duas redes Docker internas, sem encaminhamento IP no relay e sem peer direto Terra–Lua. |

A resposta curta: **o BPv7 é usado de verdade**; só a disponibilidade das
ligações é controlada artificialmente.

## Componentes

```mermaid
flowchart LR
    subgraph Terra
        UIT["Interface (React)"] <-->|"HTTP + WebSocket /api/live"| AT["Backend Terra (FastAPI, SQLite)"]
        AT <-->|"127.0.0.1:3000 /send, /ws"| BT["dtnd Terra"]
    end
    BT <-->|"TCPCLv4 · contacto earth-sat"| R["dtnd satélite (relay): armazenamento"]
    R <-->|"TCPCLv4 · contacto sat-moon"| BL["dtnd Lua"]
    subgraph Lua
        BL <-->|"127.0.0.1:3000"| AL["Backend Lua"]
        AL <--> UIL["Interface"]
    end
    TEL["Telemetria (host, 127.0.0.1:8090)"] -.->|"logs, /status/store, tcpdump, contact.sh"| R
```

- `backend/src/dtn_chess/bp`: cliente do dtnd (`dtn7.py`), descodificador BPv7
  (`codec.py`, `crc.py`), inspeção para a interface e leitura do fio (`wire.py`).
- `protocol`: mensagens `new_game`, `move`, `ack` (pydantic estrito, `schema_version` 1)
  e regras de xadrez (python-chess).
- `game`: serviço de jogo, decisão de receção (`inbound.py`), diário de eventos.
- `storage`: SQLite (partidas, jogadas, outbox, transmissões, receções, eventos).
- `telemetry`: processo à parte que observa os três BPAs e controla contactos.
- `frontend/src`: tabuleiro, viagem dos bundles, inspetor (Blocos BPv7, CBOR
  descodificado, Hexadecimal, Histórico) e Observatório.

## Protocolo de aplicação

Cada mensagem é JSON num bundle cujo destino é o endpoint `chess` do outro jogador.
A identidade lógica é `move_id = <game_id>:<seq>`; o bundle ID é só a identidade
de transporte. Por isso um reenvio é um **bundle novo** com o mesmo `move_id`.

| Mensagem | Campos principais | Resposta |
| --- | --- | --- |
| `new_game` | `game_id`, EIDs das cores, FEN inicial | `ack` (`ack_new_game`) |
| `move` | `move_id`, `seq`, `player`, `move` (UCI), `fen_before`, `fen_after` | `ack` (`ack_move`) com o FEN resultante |
| `ack` | referência e FEN confirmado | nenhuma |

Receção de uma jogada (`game/inbound.py`), por esta ordem:

```mermaid
flowchart TD
    M["move recebido"] --> G{"partida atual e cor do adversário?"}
    G -- não --> RJ1["rejeita: unknown/stale_game, player_mismatch"]
    G -- sim --> E{"já existe jogada com este seq?"}
    E -- "sim, mesmo conteúdo" --> D["duplicado: não aplica, volta a enviar ACK"]
    E -- "sim, conteúdo diferente" --> C["rejeita: conflict"]
    E -- não --> S{"seq = n + 1?"}
    S -- não --> F["rejeita: future_seq (tabuleiro intacto)"]
    S -- sim --> V{"turno, fen_before, legalidade, fen_after"}
    V -- falha --> RJ2["rejeita com a razão"]
    V -- ok --> A["aplica, grava e envia ACK"]
```

- **ACK implícito**: uma jogada válida do adversário confirma a jogada anterior
  do jogador local que ainda esperava ACK (T4b).
- **Reenvio**: manual, a partir da interface ou de `POST /api/messages/resend`;
  cria sempre um bundle novo. O esgotar do tempo de ACK só é assinalado, não reenvia
  sozinho, para que cada tentativa adicional fique visível e seja contada.
- **Persistência**: tudo o que muda o estado é gravado em SQLite antes de enviar;
  depois de reiniciar, o backend retoma a partida e as mensagens por confirmar.

## Ligação entre o BPv7 e a interface

| O que a interface mostra | De onde vem |
| --- | --- |
| Envelope a viajar Terra → Satélite → Lua | Eventos dos logs dos três `dtnd` (submissão, receção, envio, entrega) e transferências TCPCL vistas no relay; nunca um temporizador inventado |
| Envelope parado no satélite (âmbar) | O bundle está em `/status/store` do relay ou o relay registou falha de envio |
| Blocos BPv7 / CBOR / Hexadecimal | Bytes reais: no nó local (`/download` do dtnd) ou capturados no fio em cada salto; o seletor «Bytes vistos em» escolhe o ponto de observação |
| «reescrito neste salto» | Diferença entre os bytes de dois saltos do mesmo bundle (o Previous Node Block passa de `dtn://earth/` para `dtn://relay/`, +1 B) |
| Histórico | Diário SQLite do backend (decisões de receção, reenvios, ACKs) |
| Observatório | Estado dos contactos (`contact.sh status`) e armazenamento de cada BPA |

## Descobertas durante a integração

1. **Sessões TCPCL congeladas pelos contactos (corrigido).** Com `REJECT` nas
   cadeias INPUT e OUTPUT, o RST que a regra de saída gera é entregue localmente
   e a regra de entrada descartava-o. Uma ligação TCP já aberta ficava congelada:
   o BPA julgava a transferência em curso e, ao reabrir, era a retransmissão TCP
   (com recuo exponencial) que entregava os bytes. Na campanha de ensaio
   `evidence/3-aplicacao/smoke-1` isto levou um bundle **expirado** no relay até à Lua
   (enviado 12,8 s depois, com lifetime de 10 s) e o T2 de 5 s demorou 6,3 s a
   sair do relay. Nos ensaios iniciais de transporte (`evidence/1-transporte/network-r3`)
   o mesmo efeito aparece como «failed after 27.857786704s» e «30.002091587s».
   Agora a cadeia de entrada deixa passar os RST: usar um contacto fechado termina
   a sessão e o bundle volta à guarda do BPA, que tenta de novo a cada segundo
   (`evidence/3-aplicacao/smoke-2`).
2. **O dtn7-rs não verifica o lifetime na receção.** O bundle do ponto 1 foi
   entregue à aplicação depois de expirar. Com a correção já não acontece, mas a
   proteção final da aplicação continua a ser a deduplicação por `move_id`: o
   reenvio contou como duplicado e a jogada só foi aplicada uma vez.
3. **`/status/store` mantém marcas de apagados.** Entradas com `Deleted` não são
   bundles guardados; a telemetria e os testes só contam as restantes.
4. **tcpdump em contentores sem root.** O perfil AppArmor do host para o
   `tcpdump` recusa sinais, por isso a captura termina fechando o stdin (o `cat`
   termina e o tcpdump sai com SIGPIPE no pacote seguinte). Ver `telemetry/lab.py`.
