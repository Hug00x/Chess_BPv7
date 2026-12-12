# Estado da validação

Atualizado em 12/12/2026. Foram executados ensaios reais em **três contentores
no mesmo Ubuntu/WSL**, com Docker Engine 29.8.0 e Compose v5.5.1.

## Verificado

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

Estas são verificações funcionais iniciais: uma execução por direção/condição,
sem campanha estatística. T3 não inclui reenvio de jogada, ACK ou FEN.
Não foi concluída a fase integral do MVP: falta integrar a aplicação e recolher
a captura visual pedida no plano, além dos ensaios em dois portáteis.

## Comandos executados para a validação final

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

## Diagnóstico preservado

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

## Ainda dependente da aplicação / hardware

- Integração de jogadas, ACK, reenvio, SQLite e comparação de FEN.
- T3 com reenvio da mesma jogada e T4 completos.
- Campanha de repetições e gráficos de resultados.
- Montagem LAN em dois portáteis.
- Screenshot da captura no Wireshark, póster final e gravação de segurança.

