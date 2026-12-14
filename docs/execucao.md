# Executar, testar e reproduzir

Todos os comandos correm a partir da pasta do repositório, no Ubuntu/WSL, com
Docker Engine e Compose. Em Docker sem root, exportar primeiro o socket:
`export DOCKER_HOST=unix:///run/user/$(id -u)/docker.sock`.

## 1. Laboratório e aplicação (um computador)

```bash
docker compose -f infra/compose.local.yml build earth          # BPA dtn7-rs (só a primeira vez)
(cd frontend && npm ci && npm run build)                       # interface em frontend/dist
docker compose -f infra/compose.local.yml -f infra/compose.app.yml up -d --build --wait
```

- Terra: <http://127.0.0.1:8001> · Lua: <http://127.0.0.1:8002>
- Os backends partilham o espaço de rede do BPA local e falam com o `dtnd` em
  `127.0.0.1:3000`; nenhuma API dos BPAs fica publicada.

Durante o desenvolvimento, `-f infra/compose.dev.yml` monta `backend/src` e
`frontend/dist` sem reconstruir a imagem (reiniciar os contentores `*-app`
para carregar código novo).

## 2. Telemetria (viagem dos bundles e Observatório)

```bash
uv run --project backend python -m dtn_chess.telemetry \
  --compose-file infra/compose.local.yml --compose-file infra/compose.app.yml
```

Escuta em `127.0.0.1:8090`. Lê os logs e o armazenamento dos três BPAs, captura
o TCPCLv4 no relay e permite abrir/fechar contactos no Observatório
(`--read-only` desliga esse controlo). Sem ela, a aplicação joga na mesma; só
perde a vista da rede.

## 3. Contactos

```bash
bash infra/contact.sh close sat-moon     # relay deixa de falar com a Lua
bash infra/contact.sh open sat-moon
bash infra/contact.sh restore            # abre os dois
bash infra/contact.sh status             # {"earth-sat":"open","sat-moon":"closed"}
```

Fechar um contacto rejeita o TCP/4556 entre os dois pares e termina as sessões
TCPCL que o usem; o bundle fica à guarda do BPA, que tenta de novo a cada segundo
(ver [arquitetura](arquitetura.md#descobertas-durante-a-integração)).

## 4. Testes

```bash
cd backend
uv run ruff check src tests && uv run pytest              # unitários (sem Docker)
TEST_HOOKS=1 docker compose -f ../infra/compose.local.yml -f ../infra/compose.app.yml up -d
uv run pytest -m integration tests/integration            # contra os BPAs reais
cd ../frontend && npx tsc --noEmit && npx vitest run
```

Os testes de integração jogam partidas reais pelos três `dtnd`: partida completa
com FEN igual nos dois lados, duplicado, ACK perdido, sequência do futuro e
store-carry-forward com um contacto fechado. `TEST_HOOKS=1` ativa apenas os dois
pontos de instrumentação usados por T4b/T4c (descartar o próximo ACK e enviar uma
mensagem em bruto); por omissão essas rotas nem são registadas.

## 5. Campanha T1–T4 e análise

```bash
TEST_HOOKS=1 docker compose -f infra/compose.local.yml -f infra/compose.app.yml up -d
uv run --project backend python experiments/run_app.py --run-id app-r2
uv run --project backend --group analysis python experiments/analyze.py --run-id app-r2
```

- `run_app.py` repete cada teste 10 vezes (T2 com 10 s e 60 s), cerca de 20 minutos,
  e grava em `evidence/3-aplicacao/<run-id>/` eventos CSV, `relay.pcap`, logs dos BPAs e das
  aplicações, auditorias SQLite por repetição, `results.json`, `summary.json` e
  `SHA256SUMS`. O `run-id` tem de ser novo.
- `analyze.py` escreve `experiments/results/<run-id>/` (métricas e tabelas) e
  `experiments/figures/<run-id>/` (figuras em modo claro e escuro, SVG e PNG).

## 6. Captura de ecrã do Wireshark

```bash
docker build -t dtn-chess-wireshark:local experiments/wireshark
docker run --rm -i dtn-chess-wireshark:local tshark -r - -Y bpv7 < evidence/3-aplicacao/app-r1/relay.pcap
docker run --rm -i -v "$PWD/experiments/wireshark/shot.sh:/shot.sh:ro" dtn-chess-wireshark:local \
  sh /shot.sh <frame> < evidence/3-aplicacao/app-r1/relay.pcap > wireshark.png
```

O Wireshark abre a captura num ecrã virtual, seleciona o frame e expande os
protocolos TCPCLv4 e BPv7. A captura entra pelo stdin porque o perfil AppArmor do
host impede o TShark de ler ficheiros montados.

## 7. Dois portáteis

Ver [dois portáteis](dois-portateis.md).

## Parar

```bash
docker compose -f infra/compose.local.yml -f infra/compose.app.yml stop
```

Não usar `down -v` entre partidas: apagaria o armazenamento dos BPAs e o SQLite.
