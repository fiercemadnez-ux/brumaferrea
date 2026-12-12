# Mundo procedural

O mundo aberto não depende mais de `assets/world/overworld.glb`. O arquivo
binário (61 MB via Git LFS) chegava corrompido/ilegível em algumas máquinas,
então o mundo passou a ser gerado por código em
`scripts/procedural_world.gd`, a partir de uma semente fixa
(`PROCEDURAL_WORLD_SEED`, hoje `16983215`, a mesma seed histórica do mapa).

A mesma semente sempre gera o mesmo mundo: saves, casas reservadas, NPCs,
missões e locais de coleta continuam estáveis entre sessões. Trocar a
semente gera outro continente, mas invalida posições salvas de campanhas
antigas.

## O que é gerado

- Terreno de 3.600 × 3.600 unidades (ruído simplex + cristas de montanha +
  queda para o oceano nas bordas), com cores por altura/umidade/inclinação
  e colisão por `HeightMapShape3D`.
- Oceano no nível 0 (`OW_Ocean`, usado para detectar o nível do mar).
- As 28 cidades (`settlement_01` … `settlement_28`, mesmos IDs e nomes de
  `docs/nomenclatura_geografica.md`), posicionadas em terra firme com o
  terreno aplainado ao redor, praça, caminhos e cerca de 796 edifícios no
  total. Cada cidade tem estalagem, loja, oficina, estábulo, depósito,
  posto da guarda, poço, mirante e 13–22 casas; Espinhal também tem salão
  comunal, templo e biblioteca.
- Os 24 pontos de interesse (`poi_001` … `poi_024`) nos mesmos tipos do
  mapa antigo: acampamentos, ruínas, santuários, grutas, torres de vigia e
  4 criptas (entradas jogáveis).
- Estradas ligando as cidades (árvore geradora mínima + ligações entre
  vizinhas), rios que descem o gradiente até o mar, florestas e rochas via
  `MultiMesh`, casa da bruxa isolada (`OW_WitchHut`) e marcadores de spawn
  de campo.

## Contratos com o resto do jogo

O gerador produz os mesmos nomes que os sistemas já esperavam do GLB:

- Marcadores `Node3D`: `settlement_XX`, `poi_XXX_<tipo>`,
  `inicio_jogador`, `spawn_<tipo>_N` (lidos por
  `overworld.gd::_collect_markers`).
- Edifícios como `MeshInstance3D` únicos nomeados
  `proc_settlement_XX_building_NNN_<tipo>`, fachada no +Z local (lidos por
  `npc_society.gd::_collect_buildings`). Janelas e a lanterna da porta usam
  o material `LanternGlow`, que o overworld acende à noite.
- `OW_Terrain`, `OW_Ocean`, `OW_Roads`, `OW_River_NN`,
  `OW_Landmark_XXX_<tipo>` e `OW_WitchHut`.
- `get_green_mask_image()` fornece a máscara de vegetação do
  `environment_details.gd`, coerente com o terreno gerado.

## Menu e criação de personagem

A paisagem do menu e o mapa de escolha da cidade natal também usam o
mundo procedural (mesma semente), então o que o jogador vê no menu é o
mundo onde vai jogar. A câmera do menu sobrevoa Espinhal.

## Voltar ao GLB

O `overworld.glb` continua no repositório. Para voltar a usá-lo no jogo,
mude `USE_PROCEDURAL_WORLD` para `false` em `scripts/overworld.gd` (menu e
criação de personagem continuam procedurais). Só faça isso com o arquivo
íntegro na máquina (`git lfs pull`).
