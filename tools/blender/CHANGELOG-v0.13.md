# Daggerfall Overworld Generator v0.13.0

Pacote de desempenho e visual sobre a v0.12.0, sem mudar o contrato de nomes
que o Brumaférrea usa (`settlement_XX_building_NNN_tipo`, `OW_Terrain`,
`OW_LanternGlow`, marcadores e metadados continuam iguais).

## O que mudou

- **Atlas das construções**: as 12 superfícies não-emissivas de uma casa
  (paredes, telhados, madeira, pedra, porta, vidro) viraram células de uma
  textura/material só (`OW_BuildingAtlas`, 2048², células de 512px com o
  padrão repetido 2×2). Cada construção exporta **2 primitivas** (atlas +
  lanterna emissiva) em vez de ~8.
- **Janelas e lanternas em planos**: moldura/vidro/travessa e o vidro da
  lanterna são quads sobre a parede, não caixas completas com faces escondidas.
- **Vegetação em chunks 4×4**: `OW_TreeTrunks_Cx_y` / `OW_TreeCanopies_Cx_y`
  permitem culling por frustum no Godot. Copas sem o nível 2 de icosfera,
  pinheiros com 4 tiers de 7 lados, troncos de 6 lados e 3 anéis.
- **Ruas internas estreitas + praça**: nova opção "Largura das ruas internas"
  (padrão 4,2 m, contra 7 m das estradas) e praça de pedra de 10 m de raio
  pintada no centro de cada assentamento.
- **Exportação enxuta**: imagens em JPEG (nenhuma textura tem alfa), sem
  vertex colors (a máscara de estradas já está pintada na textura), sem a
  camada `WorldUV` sem uso, sem UV em oceano/rios (material chapado) e a
  malha `OW_Terrain-colonly` fora do GLB por padrão (nova opção no painel
  para incluí-la).
- **Validação pós-exportação**: o botão de exportar confere o GLB gerado e
  reporta tamanho, nós, primitivas, nós com metadados e imagens JPEG, com
  aviso se faltar `OW_Terrain`, se nenhum nó tiver `extras` ou se a malha de
  colisão tiver entrado.
- **Limpeza**: imagens/materiais `OW_*` órfãos de gerações anteriores são
  removidos; `bl_info` agora concorda com a versão (0.13.0).
- Correção: campos de fazenda ganharam UV projetado (a cerca de madeira usa
  textura e não tinha UV).

## Como instalar

Substitua o arquivo do addon pela v0.13.0 (ou instale como addon novo no
Blender: Edit → Preferences → Add-ons → Install). Mundos gerados com a
v0.12 continuam abrindo; basta gerar de novo para ganhar as otimizações.
