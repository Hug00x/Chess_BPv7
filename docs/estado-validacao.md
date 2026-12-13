# Estado da validação

Atualizado em 13/12/2026. Todos os ensaios correram em **três contentores no
mesmo computador** (BPAs dtn7-rs reais; contactos emulados com iptables).

## Aplicação: campanha T1–T4 (`app-r1`)

Executada com `experiments/run_app.py`, 10 repetições por condição, commit
`951a2ff` sem alterações por registar. Resumo completo e figuras:
[experiments/results/app-r1/resumo.md](../experiments/results/app-r1/resumo.md).

| Condição | Passou | O que verifica |
| --- | --- | --- |
| T1 | 10/10 | Partida completa nos dois sentidos, mesmo FEN nos dois lados; p50 Terra→Lua 4 ms, RTT até ao ACK 10 ms |
| T2-10s | 10/10 | Jogada retida no satélite com o relay isolado 10 s; entregue depois de abrir, sem reenvio da Terra |
| T2-60s | 10/10 | O mesmo com 60 s de isolamento |
| T3 | 10/10 | Lifetime 10 s com o contacto fechado: expira no satélite, não chega à Lua; o reenvio da aplicação é aplicado uma vez |
| T4a | 10/10 | A mesma jogada reenviada num bundle novo: aplicada uma vez, ACK repetido |
| T4b | 10/10 | ACK descartado: a jogada seguinte confirma a anterior (ACK implícito) |
| T4c | 10/10 | Sequência do futuro rejeitada; com a ordem certa os dois lados convergem |

Uma descoberta desta campanha mudou o `infra/contact.sh`: o RST com que o
`REJECT` termina as sessões TCPCL era descartado pela própria regra de entrada,
pelo que as sessões ficavam congeladas e o TCP entregava os bytes depois de
reabrir, mesmo de um bundle já expirado (evidência em `evidence/app/smoke-1`;
correção verificada em `evidence/app/smoke-2`). Detalhe em
[arquitetura.md](arquitetura.md).

## Transporte: ensaios da fase 1

Executados com Docker Engine 29.8.0 e Compose v5.5.1, em Ubuntu/WSL.

### Verificado

| Verificação | Resultado | Evidência |
| --- | --- | --- |
| Três BPAs, descoberta desativada e peers estáticos | Confirmado | `evidence/fase1/network-r3/*-nodeid.json`, `*-peers.json`, logs e Compose resolvido |
| Tentativa TCP direta Terra-Lua e Lua-Terra | Ambas falharam; duas redes internas e IP forwarding desligado | `network-r3/commands.log` e `events.csv` |
| T1 de transporte nos dois sentidos | Uma sonda entregue por direção | `network-r3/summary.json`, CBOR, logs e PCAP |
| T2 de transporte com 10 s e 60 s de isolamento | Sondas retidas no relay e entregues depois sem novo envio | `network-r3/events.csv`, snapshots de armazenamento e PCAP |
| T3 de transporte, lifetime 20 s e espera 23 s após observar armazenamento | Expiração observada no relay; ausência de entrega ao endpoint após reabertura | `evidence/fase1/expiry-r4/summary.json`, `T3-expiry-observed.log` e logs |
| Envio JSON em frame WebSocket binário e receção via subscrição | Confirmado com ID, origem, destino e payload iguais | `evidence/api/api-r1/results.json` |
| Envio HTTP pelo BPA e receção via WebSocket | Confirmado; origem é o ID do nó | `evidence/api/api-r1/results.json` |
| Captura real descodificada pelo TShark 4.6.4 | TCPCLv4 e BPv7; CRCs presentes com estado Good; zero frames malformados/CRC falhado | `network-r3/relay.pcap`, `bpv7-dissection.txt` e `dissection-summary.json` |

Os contactos de T2 não se sobrepõem **durante o intervalo de envio-entrega de
cada sonda**. O restauro de ambos os contactos ocorre depois da entrega, fora
dessa condição. Na captura há 10 frames BPv7 descodificados; isso não significa
10 jogadas nem 10 entregas únicas.

Estas foram verificações funcionais de transporte: uma execução por
direção/condição, sem jogadas, ACK ou FEN (isso é a campanha `app-r1` acima).

### Comandos executados

No Ubuntu/WSL, a partir da pasta do projeto:

```bash
docker compose -f infra/compose.local.yml build earth
python3 experiments/run_network.py --run-id network-r3 --holds 10 60 --expiry
python3 experiments/run_network.py --run-id expiry-r4 --only-expiry
python3 experiments/check_api.py --run-id api-r1
```

O primeiro destes executores passou T1/T2 e terminou com uma falha de identificação
do texto do evento de expiração. O ensaio seguinte repetiu apenas T3 depois de
corrigir essa identificação. Não se alterou o resumo da execução anterior.
O `run-id` tem de ser novo para repetir estes comandos.

No PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File experiments/dissect.ps1 -Pcap evidence/fase1/network-r3/relay.pcap
```

### Diagnóstico preservado

- `evidence/preparation/build.log`: falha de compilação do workspace upstream
  por incompatibilidade de versões dos exemplos.
- `evidence/preparation/build-final.log`: compilação depois de excluir os exemplos.
- `evidence/preparation/build-locked.log`: compilação com dependências fixadas.
- `evidence/fase1/network-initial/`: primeiro ensaio via WebSocket; falhou por
  CRC ainda não calculado antes da validação. Não é uma execução de sucesso.
- `evidence/fase1/network-crc1/`: CRC corrigido; envio ainda falhou porque o
  padrão de origem `*` não cobria os separadores `/` do EID. As rotas usam agora `**`.
- `evidence/fase1/network-r3/`: T1/T2 passaram; o executor não reconhecia a mensagem
  `is too old, deleting it` como expiração. O log original mostra a remoção e é
  preservado. O reconhecimento foi corrigido e validado novamente em `expiry-r4`.

## Ainda por fazer

- Montagem em dois portáteis: os ficheiros estão em `infra/lan/` e o procedimento
  em [dois-portateis.md](dois-portateis.md), mas ainda não foi ensaiada.
- Screenshot do Wireshark para a campanha `app-r1`: a ferramenta está em
  `experiments/wireshark/` (ver [execucao.md](execucao.md)).

A gravação de segurança está em [docs/video/demo-aplicacao.mp4](video/demo-aplicacao.mp4).

