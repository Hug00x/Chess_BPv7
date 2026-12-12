# Plano de experiências e evidências

## Separar transporte de aplicação

`run_network.py` ensaia só transporte. `T1-earth` e `T1-moon` enviam uma sonda por
direção; T2 usa sondas em contactos alternados. T3 observa a expiração no log.
Não contam como T1-T4 completos do jogo nem como uma campanha estatística.

| Teste integrado | Preparação e ação | Critério de aceitação | Evidência necessária |
| --- | --- | --- | --- |
| T1 | Ambos os contactos abertos; sequência legal fixa nos dois sentidos | Cada jogada entregue e aplicada uma vez; FEN final igual | Logs dos backends/BPAs, CSV, PCAP e FENs |
| T2 | Fechar relay-Lua; enviar; observar retenção; fechar Terra-relay antes de abrir relay-Lua | Entrega posterior sem reenvio e sem percurso simultâneo; tabuleiro remoto não muda antes | Instantes reais de contacto, presença no relay, entrega, captura dos tabuleiros |
| T3 | Lifetime inferior ao isolamento | Expiração observada e ausência de aplicação; depois mesmo `move_id` num novo bundle sem duplicar | Log de expiração com bundle ID, novo ID, estado SQLite e FEN |
| T4a | Reenviar jogada lógica num novo bundle | Só uma aplicação; ACK repetível | IDs de transporte distintos, mesma identidade lógica, contador de aplicações |
| T4b | Impedir apenas o ACK através de instrumentação do teste | Jogada seguinte válida resolve pendência; sem bloqueio | Log da injeção, evento de confirmação implícita e FEN final |
| T4c | Entregar sequência futura antes da esperada; depois reenviar na ordem correta | Rejeição explícita; convergência final | Sequências, razões de rejeição e FEN |

Fechar um contacto bloqueia também outras mensagens: não prova perda seletiva de
ACK. T4b precisa de um mecanismo explícito do teste da aplicação, desligado no modo
normal e documentado. Para T4a, a deduplicação BP de um bundle com o mesmo ID não
substitui o teste de deduplicação lógica entre bundles distintos.

## Condições e repetições planeadas

- Separar resultados `local_3_contentores_1_host` e `lan_2_hosts`.
- T2: pelo menos 10 s e 60 s de isolamento, sem sobreposição de contactos.
- Começar com 10 repetições por condição e registar o número efetivamente concluído.
- Fixar sequência de jogadas, lifetime, duração, versões, seed se existir aleatoriedade,
  e estado inicial. Usar partidas novas/estado limpo entre repetições do jogo.
- Verificar relógios antes dos testes em dois hosts; sem sincronização medida,
  preferir RTT medido no mesmo relógio.

## CSV e cálculo das métricas

Os CSV de transporte incluem os campos da proposta e mais `observer_elapsed_s`
e `evidence_file`. `game_id`/`move_id` ficam vazios porque a sonda não é uma jogada.
`size_bytes` é tamanho do payload no envio e do CBOR na receção; estes eventos têm
unidades de camada diferentes e não devem ser somados como bytes no fio.

`observer_elapsed_s` usa o relógio monotónico do executor. Inclui `docker exec`,
arranque da sonda e polling; serve para ordenar as observações e não constitui
uma medição precisa de latência da rede. Usar timestamps dos eventos do BPA,
captura ou aplicação para as métricas finais e declarar a respetiva camada.

| Métrica final | Definição a usar |
| --- | --- |
| Taxa de entrega lógica | Jogadas únicas aplicadas / jogadas únicas submetidas na condição; declarar janela de observação |
| Taxa por tentativa | Bundles entregues / bundles submetidos; separar de jogadas e de ACKs |
| Latência unidirecional | Entrega menos submissão na mesma camada e base temporal; só entregas observadas |
| RTT da aplicação | ACK recebido menos envio no relógio do emissor; identificar como RTT |
| p50/p95 | Calcular sobre as amostras válidas, com n e método de percentil explícitos |
| Retenção no relay | Primeiro envio de saída menos receção no relay; distinguir espera programada de tempo observado |
| Expirados | Exigem evento do BPA com ID/razão; falta de ACK não basta |
| Pendentes | Sem entrega/expiração observada até ao fim da janela; não os contar automaticamente como expirados |
| Bytes | Declarar camada: payload JSON, CBOR ou tráfego capturado com overhead |
| Reenvios | Tentativas BP adicionais para a mesma jogada lógica; não misturar com retransmissões TCP |
| Consistência | FEN dos dois lados e número de aplicações por `move_id` |

Gráficos do póster só depois de existir a campanha real. Um ou dois ensaios
funcionais não sustentam uma conclusão estatística sobre taxa de entrega ou p95.

