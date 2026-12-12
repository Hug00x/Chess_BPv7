# Passagem para dois portáteis

Estado: preparação; ainda não executado em dois dispositivos físicos.
O Compose local usa redes internas que só existem no motor Docker de um host.
Não usar os nomes DNS do Compose como endereços do outro portátil.

## Decisões antes de criar a configuração LAN

1. Confirmar onde corre Docker em ambos: Docker Engine no Ubuntu/WSL, Docker Desktop
   ou VM. Neste computador confirmou-se Docker no Ubuntu/WSL.
2. Escolher em que portátil corre o relay. Se corre no PC Terra, continuam a existir
   dois dispositivos físicos e três nós BPv7.
3. Reservar uma porta TCP de convergência acessível ao outro portátil e validar
   uma ligação de teste na LAN autorizada. Publicação no Docker do WSL não garante
   por si só acesso através do IP Windows.
4. Se houver NAT adicional no WSL, escolher encaminhamento explícito ou uma VM
   bridge; documentar a opção realmente usada. Qualquer regra deve limitar-se à
   porta e ao par do laboratório, com instrução de remoção.
5. Gerar as configurações por papel com IPs LAN fornecidos por `.env` local,
   manter as APIs HTTP sem acesso remoto e impedir o peer direto Terra-Lua.

Não foram alteradas regras de firewall Windows, do host Linux ou da universidade.
O script `contact.sh` atual só suporta a topologia local; a versão LAN terá de
aplicar regras aos endereços de pares observados após a tradução NAT.

## Ensaios mínimos na LAN

- Importar a imagem exportada e arrancar sem Internet.
- Registar IP/porta efetivamente usados numa nota local de execução, sem tokens.
- Confirmar os EIDs e peers estáticos de cada BPA.
- Enviar uma sonda em ambos os sentidos e confirmar passagem pelo relay no PCAP.
- Repetir contactos alternados e verificar ausência de um percurso completo.
- Ligar os backends locais e comparar FEN no fim de uma sequência legal fixa.
- Guardar a evidência numa pasta identificada `lan-2hosts`, separada dos ensaios locais.

Se a montagem LAN não ficar validada, relatar apenas o que foi demonstrado no
host local. Preparar gravação de segurança só depois de existir uma demonstração
real; esta base não contém nem afirma existir uma gravação.

