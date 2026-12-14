# DTN Chess: xadrez sobre BPv7

[![BPv7 RFC 9171](https://img.shields.io/badge/BPv7-RFC%209171-6b3fa0.svg)](https://www.rfc-editor.org/rfc/rfc9171.html)
[![TCPCLv4 RFC 9174](https://img.shields.io/badge/TCPCLv4-RFC%209174-6b3fa0.svg)](https://www.rfc-editor.org/rfc/rfc9174.html)
[![dtn7-rs](https://img.shields.io/badge/BPA-dtn7--rs%20dc26e2ad-orange.svg)](https://github.com/dtn7/dtn7-rs)
[![Python](https://img.shields.io/badge/python-3.12+-blue.svg)](backend/pyproject.toml)
[![React](https://img.shields.io/badge/frontend-React%20%2B%20TS-61dafb.svg)](frontend/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ed.svg)](infra/)

Duas pessoas jogam xadrez, uma na «Terra» e outra na «Lua». Cada jogada viaja
como um **bundle BPv7 real** pelo satélite, que a guarda enquanto o contacto com o
destino está fechado e a reencaminha quando abre. Só a intermitência dos contactos
é emulada (iptables); o transporte é o protocolo verdadeiro, observado até ao fio.

## Demonstração

[![Partida em dois computadores, com Wireshark](docs/img/demo-dois-pcs.gif)](docs/video/demo-dois-pcs.mp4)

Partida completa entre dois computadores ligados por cabo: Terra e satélite num
portátil Linux, Lua num portátil Windows/WSL2, e o Wireshark no troço
satélite–Lua. Durante os dois cortes do contacto não passa nenhum bundle na LAN.
Ao reabrir, a jogada guardada no satélite segue sozinha. Clicar no GIF abre o
[vídeo completo (1:45)](docs/video/demo-dois-pcs.mp4).

## Funcionalidades

- 🛰️ **Três nós BPv7 reais** (Terra, satélite, Lua), sem caminho direto Terra–Lua
- 📦 **Store-and-forward**: o satélite guarda os bundles enquanto o contacto está fechado
- ✂️ **Contactos controlados** com `contact.sh` (iptables no TCP/4556)
- ♟️ **Protocolo de jogo** `new_game`/`move`/`ack` com reenvio, ACK implícito e deduplicação por `move_id`
- 🔍 **Inspetor**: blocos BPv7, CBOR descodificado, hexadecimal e CRC, a partir dos bytes reais
- 🌐 **Observatório**: viagem animada dos bundles, armazenamento do satélite e captura TCPCLv4
- 💻 **Um ou dois computadores**: o mesmo código, só muda o Compose (`infra/lan/`)

## Resultados

| Ensaio | Resultado |
| --- | --- |
| Campanha T1–T4, um computador | 70 de 70 repetições cumpridas |
| Partida em dois computadores | 39 meios-lances até xeque-mate, 80 bundles na LAN |
| Bundles na rede durante os cortes | 0 (cortes de 30 s e 74 s) |
| Da jogada ao ACK (mediana) | 10 ms num computador, 41 ms em dois |

Detalhe em [docs/estado-validacao.md](docs/estado-validacao.md).

## Instalação rápida

Requer Docker com Compose, Node.js (para a interface) e [uv](https://docs.astral.sh/uv/)
(para a telemetria e os testes).

```bash
docker compose -f infra/compose.local.yml build earth        # BPA dtn7-rs (só a primeira vez)
(cd frontend && npm ci && npm run build)
docker compose -f infra/compose.local.yml -f infra/compose.app.yml up -d --build --wait
```

Terra em <http://127.0.0.1:8001>, Lua em <http://127.0.0.1:8002>.

## Utilização

#### Ver a rede

Viagem dos bundles, armazenamento, captura TCPCLv4 e botões dos contactos:

```bash
uv run --project backend python -m dtn_chess.telemetry \
  --compose-file infra/compose.local.yml --compose-file infra/compose.app.yml
```

#### Abrir e fechar contactos

```bash
bash infra/contact.sh close sat-moon   # o satélite deixa de falar com a Lua
bash infra/contact.sh open sat-moon
bash infra/contact.sh restore          # abre os dois
bash infra/contact.sh status           # {"earth-sat":"open","sat-moon":"open"}
```

#### Saída

Uma jogada feita com o contacto satélite–Lua fechado fica no satélite e só chega
quando o contacto reabre:

```text
Terra  e2e4 → bundle dtn://earth/chess → dtn://moon/chess   (entregue, ACK em ~10 ms)
       contact.sh close sat-moon
Terra  g1f3 → bundle guardado no satélite                    (Lua continua na posição anterior)
       contact.sh restore
Lua    g1f3 aplicada → ACK                                   (mesma posição nos dois lados)
```

#### Dois computadores

Terra e satélite num computador, Lua noutro, na mesma rede: ver
[docs/dois-portateis.md](docs/dois-portateis.md).

#### Testes, campanha e Wireshark

Ver [docs/execucao.md](docs/execucao.md).

## Estrutura

| Pasta | Conteúdo |
| --- | --- |
| `infra/` | Imagem do BPA, Compose do laboratório e da aplicação, `contact.sh`; `infra/lan/` para dois computadores |
| `backend/` | Aplicação (FastAPI + SQLite), descodificador BPv7/CBOR/CRC, leitor TCPCLv4 e telemetria |
| `frontend/` | Interface (React): tabuleiro, inspetor e Observatório |
| `experiments/` | Ensaios de transporte, campanha T1–T4, análise e figuras |
| `evidence/` | Evidência bruta por fase: `0-build`, `1-transporte`, `2-api-bpa`, `3-aplicacao`, `4-dois-pcs` |
| `docs/` | Documentação e vídeo |

## Documentação

- 🏗️ [Arquitetura](docs/arquitetura.md): o que é real e o que é emulado, protocolo, descobertas
- ▶️ [Execução e reprodução](docs/execucao.md)
- ✅ [Estado da validação](docs/estado-validacao.md): campanha T1–T4, transporte e dois computadores
- 💻 [Dois portáteis](docs/dois-portateis.md)
- ⚙️ [Decisão sobre o BPA](docs/decisao-bpa.md): versão do dtn7-rs e correção local do CRC
- 📊 [Resultados da campanha](experiments/results/app-r1/resumo.md)

## Modo offline

```bash
mkdir -p output/offline
docker image save -o output/offline/dtn-chess.tar dtn-chess-bpa:dc26e2ad-crc1 dtn-chess-app:local
# no outro computador:
docker image load -i output/offline/dtn-chess.tar
```

Na demonstração usar `up --no-build`. Não usar `down -v` para parar uma partida:
apagaria o armazenamento dos BPAs e o SQLite.

## Equipa

Projeto de Arquiteturas Avançadas de Redes (mestrado, 2026/27).

- Daniel Cardoso (M16845)
- Francisco Pereira (M16138)
- Hugo Serra (M16951)

## Referências

Burleigh, S., Fall, K. and Birrane, E. (2022). Bundle Protocol Version 7.
RFC 9171, IETF. [rfc9171](https://www.rfc-editor.org/rfc/rfc9171.html)

Sipos, B., Demmer, M., Ott, J. and Perreault, S. (2022). Delay-Tolerant Networking
TCP Convergence-Layer Protocol Version 4. RFC 9174, IETF.
[rfc9174](https://www.rfc-editor.org/rfc/rfc9174.html)

dtn7-rs: implementação do Bundle Protocol em Rust. [github.com/dtn7/dtn7-rs](https://github.com/dtn7/dtn7-rs)
