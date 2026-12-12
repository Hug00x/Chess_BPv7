# Ligar a aplicação ao laboratório

Esta interface é a base para integrar o xadrez do colega. As mensagens `move`,
`ack` e `new_game`, as regras do jogo e a persistência da partida pertencem à
aplicação. O transporte não interpreta esses payloads.

## Rede local de cada jogador

O backend deve aceder apenas ao BPA do seu jogador. Um exemplo a adaptar ao
Compose da aplicação, ainda sem implementação de backend neste repositório:

```yaml
services:
  earth-backend:
    build: ../backend
    network_mode: "service:earth"
    depends_on:
      earth:
        condition: service_healthy
    environment:
      BPA_HTTP_URL: http://127.0.0.1:3000
      BPA_WS_URL: ws://127.0.0.1:3000/ws
      LOCAL_EID: dtn://earth/chess
      REMOTE_EID: dtn://moon/chess
```

Repetir para Lua com EIDs trocados. Os nomes das variáveis são uma proposta para
o backend, não opções do BPA. O servidor da aplicação deve escutar em porta
diferente de 3000. Se o frontend precisar de uma porta publicada, a publicação
faz-se no serviço `earth`/`moon`, que detém o namespace, apenas na interface local.
Não publicar a API do BPA para resolver o acesso do backend.

## Envio pelo BPA local

1. Abrir `ws://127.0.0.1:3000/ws`.
2. Enviar o comando de texto `/json`; confirmar `200 tx mode: JSON`.
3. Enviar um **frame binário** com o seguinte objeto JSON em UTF-8:

```json
{
  "src": "dtn://earth/chess",
  "dst": "dtn://moon/chess",
  "delivery_notification": false,
  "lifetime": 300000,
  "data": "<base64 dos bytes JSON da mensagem da aplicação>"
}
```

O BPA constrói o bundle. A resposta `200 Sent bundle <id> with <n> bytes`
confirma apenas a submissão local. Guardar o ID real sem o confundir com `move_id`.
Não reenviar o próprio ACK por HTTP direto ao adversário.

## Receção pelo BPA local

No modo `/json`, enviar o comando de texto:

```text
/subscribe dtn://earth/chess
```

O endpoint já está registado no ficheiro TOML. Após a confirmação `200 subscribed`,
os frames de dados contêm `bid`, `src`, `dst` e `data` em base64. Descodificar
os bytes e só então entregar o payload ao protocolo de xadrez.
Na revisão testada também são devolvidos `cts` e `lifetime` em milissegundos;
ver a resposta efetiva em `evidence/api/api-r1/results.json`.
Manter a ligação ativa e responder aos pings com uma biblioteca WebSocket.
Não abrir simultaneamente dois consumidores para o mesmo endpoint.

`experiments/bp_probe.py` é um exemplo executável da comunicação com a API.
Os testes de rede usam `lab` para não consumir mensagens do jogo. A aplicação
deve implementar o seu adaptador isolado e a recuperação de mensagens pendentes.

## Pontos a fechar na aplicação

| Tema | Contrato proposto |
| --- | --- |
| Sequência | `last_applied_seq = n`; próxima admissível = `n+1`; valores maiores são futuros |
| Identidade lógica | `game_id`, `move_id`, `seq` estáveis entre reenvios |
| Identidade de transporte | Novo bundle e novo timestamp BPv7 em cada tentativa de envio |
| Duplicado | Repetir ACK apenas se identidade e conteúdo coincidirem com a jogada persistida |
| Conflito | Mesmo ID/seq com conteúdo diferente: rejeitar e registar, sem aplicar nem confirmar |
| Persistência | Aplicação da jogada e registo de deduplicação na mesma transação SQLite |
| FEN | Uma convenção de serialização acordada; validar no backend e testar também roque, promoção e en passant |
| ACK | Validar `game_id`, `move_id`, `seq`, origem e `fen_applied` antes de limpar a pendência |
| ACK perdido | Uma jogada seguinte válida pode confirmar implicitamente a anterior |
| Tempo | Sem ACK, timeout da aplicação e expiração observada são estados diferentes |
| Partida inicial | Mesmo `game_id`, cores e posição inicial por acordo manual ou `new_game` via BPv7 |

Estas regras clarificam a proposta; não afirmam que o código do colega já as
implementa. A primeira integração deve enviar uma jogada real nos dois sentidos
e terminar com FEN igual nos dois lados, antes de acrescentar o inspetor visual.

