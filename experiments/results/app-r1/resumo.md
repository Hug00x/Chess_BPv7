# Campanha app-r1

Condição `local_3_contentores_1_host`; commit `951a2ff`; 10 repetições planeadas por condição. Gerado por `experiments/analyze.py` a partir de `evidence/3-aplicacao/app-r1`.

## Resultado por condição

| Condição | Concluídas / executadas |
| --- | --- |
| T1 | 10/10 |
| T2-10s | 10/10 |
| T2-60s | 10/10 |
| T3 | 10/10 |
| T4a | 10/10 |
| T4b | 10/10 |
| T4c | 10/10 |

## Entregas

| Condição | Jogadas aplicadas / submetidas | Bundles entregues / submetidos | Expirados (BPA) | Pendentes |
| --- | --- | --- | --- | --- |
| T1 | 120/120 | 260/260 | 0 | 0 |
| T2-10s | 10/10 | 40/40 | 0 | 0 |
| T2-60s | 10/10 | 40/40 | 0 | 0 |
| T3 | 10/10 | 40/50 | 10 | 0 |
| T4a | 10/10 | 60/60 | 0 | 0 |
| T4b | 20/20 | 50/50 | 0 | 0 |
| T4c | 10/10 | 50/50 | 0 | 0 |

## T1: latência (ms, camada da aplicação)

| Métrica | Emissor | n | p50 | p95 | média | mín. | máx. |
| --- | --- | --- | --- | --- | --- | --- | --- |
| one_way | Terra | 60 | 4,0 | 5,1 | 4,9 | 0,0 | 41,0 |
| one_way | Lua | 60 | 5,0 | 7,0 | 5,1 | 0,0 | 38,0 |
| rtt | Terra | 60 | 10,0 | 14,0 | 11,2 | 8,0 | 50,0 |
| rtt | Lua | 60 | 10,0 | 13,1 | 10,7 | 6,0 | 46,0 |

## T2: retenção no relay

| Isolamento | n | Retenção p50 (s) | Retenção máx. (s) | Contacto fechado p50 (s) | Após abrir p50 / p95 (ms) | Tentativas falhadas p50 |
| --- | --- | --- | --- | --- | --- | --- |
| 10 s | 10 | 11,09 | 11,74 | 10,40 | 703 / 1083 | 12 |
| 60 s | 10 | 61,08 | 61,12 | 60,40 | 686 / 722 | 62 |

## Bytes por camada (medianas, salto Terra → relay)

| Mensagem | n | JSON | Bloco primário | Blocos de extensão | Bloco de payload | Bundle CBOR | TCPCL (XFER_SEGMENT) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Jogada | 140 | 290 | 72 | 17 | 303 | 394 | 416 |
| ACK de jogada | 70 | 211 | 72 | 17 | 223 | 314 | 336 |
| Nova partida | 70 | 236 | 72 | 17 | 248 | 339 | 361 |

O bundle soma os blocos mais 2 B dos delimitadores do array CBOR. TCP/IP e o XFER_ACK de volta não estão incluídos.

## T3 e T4

| Teste | Repetição | Passou | Evidência |
| --- | --- | --- | --- |
| T3 | 1 | sim | expirou no relay às 07:43:57.926; 11 tentativas; reenvio aplicado uma vez |
| T3 | 2 | sim | expirou no relay às 07:44:11.927; 11 tentativas; reenvio aplicado uma vez |
| T3 | 3 | sim | expirou no relay às 07:44:25.926; 11 tentativas; reenvio aplicado uma vez |
| T3 | 4 | sim | expirou no relay às 07:44:39.927; 11 tentativas; reenvio aplicado uma vez |
| T3 | 5 | sim | expirou no relay às 07:44:53.926; 11 tentativas; reenvio aplicado uma vez |
| T3 | 6 | sim | expirou no relay às 07:45:07.927; 11 tentativas; reenvio aplicado uma vez |
| T3 | 7 | sim | expirou no relay às 07:45:21.926; 11 tentativas; reenvio aplicado uma vez |
| T3 | 8 | sim | expirou no relay às 07:45:35.926; 11 tentativas; reenvio aplicado uma vez |
| T3 | 9 | sim | expirou no relay às 07:45:49.926; 11 tentativas; reenvio aplicado uma vez |
| T3 | 10 | sim | expirou no relay às 07:46:03.926; 11 tentativas; reenvio aplicado uma vez |
| T4a | 1 | sim | 2 bundles, duplicados detetados: 1 |
| T4a | 2 | sim | 2 bundles, duplicados detetados: 1 |
| T4a | 3 | sim | 2 bundles, duplicados detetados: 1 |
| T4a | 4 | sim | 2 bundles, duplicados detetados: 1 |
| T4a | 5 | sim | 2 bundles, duplicados detetados: 1 |
| T4a | 6 | sim | 2 bundles, duplicados detetados: 1 |
| T4a | 7 | sim | 2 bundles, duplicados detetados: 1 |
| T4a | 8 | sim | 2 bundles, duplicados detetados: 1 |
| T4a | 9 | sim | 2 bundles, duplicados detetados: 1 |
| T4a | 10 | sim | 2 bundles, duplicados detetados: 1 |
| T4b | 1 | sim | ACK implícitos: 1 |
| T4b | 2 | sim | ACK implícitos: 1 |
| T4b | 3 | sim | ACK implícitos: 1 |
| T4b | 4 | sim | ACK implícitos: 1 |
| T4b | 5 | sim | ACK implícitos: 1 |
| T4b | 6 | sim | ACK implícitos: 1 |
| T4b | 7 | sim | ACK implícitos: 1 |
| T4b | 8 | sim | ACK implícitos: 1 |
| T4b | 9 | sim | ACK implícitos: 1 |
| T4b | 10 | sim | ACK implícitos: 1 |
| T4c | 1 | sim | rejeições: {'future_seq': 1} |
| T4c | 2 | sim | rejeições: {'future_seq': 1} |
| T4c | 3 | sim | rejeições: {'future_seq': 1} |
| T4c | 4 | sim | rejeições: {'future_seq': 1} |
| T4c | 5 | sim | rejeições: {'future_seq': 1} |
| T4c | 6 | sim | rejeições: {'future_seq': 1} |
| T4c | 7 | sim | rejeições: {'future_seq': 1} |
| T4c | 8 | sim | rejeições: {'future_seq': 1} |
| T4c | 9 | sim | rejeições: {'future_seq': 1} |
| T4c | 10 | sim | rejeições: {'future_seq': 1} |
