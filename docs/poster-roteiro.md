# Material de base para póster e apresentação

Rascunho; preencher resultados apenas com medições reais e identificar o ambiente.
O enunciado original da disciplina não foi fornecido, por isso o formato/tamanho
final do póster deve ser conferido pelo grupo.

## Texto de base para o póster

**Título:** Xadrez sobre BPv7: entrega diferida com contactos intermitentes.

**Questão:** Uma aplicação com estados locais independentes consegue trocar jogadas
quando as ligações ao relay ficam disponíveis em momentos diferentes?

**Enquadramento:** BPv7 suporta o transporte de bundles por uma rede com
conectividade intermitente. O relay armazena mensagens e encaminha-as num contacto
posterior. O xadrez fornece uma carga de trabalho cuja ordem e consistência podem
ser verificadas. Fontes: [RFC 9171](https://www.rfc-editor.org/rfc/rfc9171.html)
e [TCPCLv4, RFC 9174](https://www.rfc-editor.org/rfc/rfc9174.html).

**Método:** Três nós BPv7, rotas estáticas, duas ligações controladas e nenhum peer
direto Terra-Lua. Comparar conectividade contínua, contactos alternados, lifetime
curto e recuperação de duplicados/ACKs. Validar o transporte com PCAP e logs; validar
a aplicação com estado persistido, contadores de aplicação e FEN.

**Figura de arquitetura proposta:**

```mermaid
flowchart LR
    EA["Terra: frontend + backend"] --- EB["BPA Terra"]
    EB <-->|"TCPCLv4: contacto A"| S["BPA relay: armazenamento"]
    S <-->|"TCPCLv4: contacto B"| MB["BPA Lua"]
    MB --- MA["Lua: backend + frontend"]
```

**Resultados a inserir:** número de repetições e janela; taxa de entrega;
p50/p95 com definição da latência; retenção no relay; expirados e pendentes;
bytes por camada; FEN final; uma captura de bundle com os campos visíveis.

**Limitações a declarar:** intermitência emulada numa LAN; nenhuma simulação orbital;
ambiente local e dois hosts distinguidos; correção local no BPA; resultados
funcionais iniciais separados da campanha completa; CRC e blocos opcionais só
quando observados/verificados.

**Conclusões:** POR PREENCHER depois da integração e das experiências.

## Roteiro de demonstração de 3-5 minutos

| Momento | Ação e evidência |
| --- | --- |
| 0:00-0:40 | Identificar os dois estados locais, os três BPAs e a localização física do relay |
| 0:40-1:15 | Uma jogada com ambos os contactos abertos; mostrar o bundle e a aplicação remota |
| 1:15-2:30 | Fechar saída do relay; jogar; mostrar pendência e bundle no armazenamento; fechar entrada antes de abrir saída |
| 2:30-3:15 | Observar entrega e ACK via bundles; comparar os estados e apontar o ID real no PCAP |
| 3:15-4:15 | Explicar lifetime, reenvio e deduplicação usando resultados reais previamente recolhidos |
| 4:15-5:00 | Apresentar um gráfico com n/ambiente e reconhecer as limitações efetivamente observadas |

Antes da apresentação: importar imagens offline, restaurar contactos, acordar
partida inicial, abrir logs/captura e ensaiar. Guardar os comandos e uma gravação
real de segurança quando a integração estiver concluída.

