# DTN Chess: xadrez sobre BPv7

Duas pessoas jogam xadrez, uma na «Terra» e outra na «Lua». Cada jogada viaja
como um **bundle BPv7 real** (RFC 9171, dtn7-rs) pelo satélite, que a guarda
enquanto o contacto com o destino está fechado e a reencaminha quando abre.
Só a intermitência dos contactos é emulada (iptables); o transporte é o protocolo
verdadeiro, observado até ao fio (TCPCLv4, RFC 9174).

![Interface da Terra](docs/img/interface.png)

Vídeos: [partida em dois computadores na LAN](docs/video/demo-dois-pcs.mp4)
(1:45, com Wireshark) e [demonstração num só computador](docs/video/demo-um-pc.mp4).

## O que está aqui

| Pasta | Conteúdo |
| --- | --- |
| `infra/` | Imagem do BPA dtn7-rs, Compose do laboratório (3 nós) e da aplicação, `contact.sh`; `infra/lan/` para dois portáteis |
| `backend/` | Aplicação (FastAPI + SQLite): protocolo `new_game`/`move`/`ack`, ACK implícito, reenvio, deduplicação por `move_id`, rejeição de sequências do futuro; descodificador BPv7/CBOR/CRC e leitor TCPCLv4; telemetria do laboratório |
| `frontend/` | Interface (React): tabuleiro, viagem animada dos bundles a partir dos eventos reais, inspetor (Blocos BPv7, CBOR descodificado, Hexadecimal, Histórico) e Observatório dos contactos |
| `experiments/` | Ensaios de transporte (`run_network.py`), campanha T1–T4 da aplicação (`run_app.py`), análise e figuras (`analyze.py`), e captura do Wireshark |
| `evidence/` | Evidência bruta por fase: `0-build`, `1-transporte`, `2-api-bpa`, `3-aplicacao` (campanha T1–T4), `4-dois-pcs` |
| `docs/` | Arquitetura, execução, estado da validação, dois portáteis, decisão sobre o BPA, vídeos |

## Começar

```bash
docker compose -f infra/compose.local.yml build earth
(cd frontend && npm ci && npm run build)
docker compose -f infra/compose.local.yml -f infra/compose.app.yml up -d --build --wait
```

Terra em <http://127.0.0.1:8001>, Lua em <http://127.0.0.1:8002>. Para ver a rede
(viagem dos bundles, armazenamento, captura TCPCLv4, abrir/fechar contactos):

```bash
uv run --project backend python -m dtn_chess.telemetry \
  --compose-file infra/compose.local.yml --compose-file infra/compose.app.yml
```

Testes, campanha, análise, Wireshark e paragem: [docs/execucao.md](docs/execucao.md).

## Contactos

```bash
bash infra/contact.sh close sat-moon   # o satélite deixa de falar com a Lua
bash infra/contact.sh open sat-moon
bash infra/contact.sh restore          # abre os dois
bash infra/contact.sh status           # {"earth-sat":"open","sat-moon":"open"}
```

O script atua só no TCP/4556 entre os pares, dentro dos contentores. As duas redes
Docker são internas e o relay não encaminha IP, por isso a Terra e a Lua só falam
através do satélite. As sub-redes `172.30.71.0/24` e `172.30.72.0/24` são do
laboratório virtual; se colidirem com outra rede Docker, mudar Compose, peers e script.

## Ensaios de transporte (fase 1)

Antes da aplicação, o transporte foi validado só com payloads de laboratório:

```bash
python3 experiments/run_network.py --run-id ensaio-01 --holds 10 60 --expiry
python3 experiments/check_api.py --run-id api-01
```

A evidência fica em `evidence/1-transporte/` e `evidence/2-api-bpa/`. Estes ensaios
não validam jogadas nem ACKs; isso é a campanha T1–T4 da aplicação
(`evidence/3-aplicacao/`).

## Documentação

- [Arquitetura](docs/arquitetura.md): o que é real e o que é emulado, protocolo,
  ligação entre o BPv7 e a interface, descobertas.
- [Execução e reprodução](docs/execucao.md)
- [Estado da validação](docs/estado-validacao.md): campanha T1–T4, transporte e dois computadores
- [Dois portáteis](docs/dois-portateis.md)
- [Decisão sobre o BPA](docs/decisao-bpa.md)
- Resultados da campanha: [experiments/results/app-r1/resumo.md](experiments/results/app-r1/resumo.md)

## Modo offline

```bash
mkdir -p output/offline
docker image save -o output/offline/dtn-chess.tar dtn-chess-bpa:dc26e2ad-crc1 dtn-chess-app:local
# no outro computador:
docker image load -i output/offline/dtn-chess.tar
```

Na demonstração usar `up --no-build`. Não usar `down -v` para parar uma partida:
apagaria o armazenamento dos BPAs e o SQLite.
