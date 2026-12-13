"""DTN Chess: aplicação de xadrez cujas mensagens viajam em bundles BPv7 reais.

O pacote está dividido por responsabilidade:

- ``bp``: adaptador para o Bundle Protocol Agent local (dtn7-rs) e descodificação BPv7;
- ``protocol``: mensagens da aplicação e regras de xadrez;
- ``storage``: persistência SQLite;
- ``game``: casos de uso e máquina de estados da partida;
- ``api``: HTTP/WebSocket entre o frontend e o backend local;
- ``monitoring``: observação do armazenamento do BPA local e temporizadores;
- ``telemetry``: observador opcional do laboratório (nunca transporta jogadas).
"""
