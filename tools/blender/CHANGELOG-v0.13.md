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

## v0.13.1 — florestas densas e muralha estável

- **Florestas densas**: a amostragem de árvores saiu da grade do terreno
  (~43 m entre candidatos, ~330 árvores no mundo) para uma grade fina de
  ~8 m com agrupamento em família no núcleo da mata e clareiras nas bordas.
  Densidade padrão subiu de 0,55 para 0,8.
- **Sub-bosque**: arbustos, mudas, pedras aflorando e troncos caídos
  espalhados ao redor das árvores.
- **Muralha**: origem no centro da cidade (antes vértices em coordenadas do
  mundo com origem em 0,0,0 — o Godot media culling/distância a partir da
  origem do mundo e a muralha sumia conforme o ângulo), mais grossa
  (1,7 m pedra / 0,8 m paliçada) e com ameias.
- No jogo (`overworld.gd`), muralhas deixaram de ser tratadas como detalhe
  de 135 m com fade: usam a distância de construção (420 m), sem fade e com
  material de dois lados, como as casas.

## v0.13.2 — rios detalhados

- Água do rio com seção transversal de 7 pontos e UV de fluxo (UV.x atravessa
  o rio, UV.y desce a cada ~12 m), material próprio `OW_RiverWater`
  translúcido — antes era uma fita de 2 vértices com o material do oceano.
- No jogo, o `OW_RiverWater` do GLB e os rios do mundo procedural usam o
  shader `shaders/procedural_river.gdshader`: cor por profundidade, espuma
  nas margens e correnteza animada rio abaixo.
- Mundo procedural: rios planejados antes do terreno e canal escavado no
  `height_at` (leito, margens, colisão coerentes), meandros, afluentes,
  largura crescente rio abaixo, leito de cascalho, terra molhada, juncos,
  pedras, troncos, vitórias-régias, bancos de areia, espuma nas corredeiras
  e pontes de pedra onde as estradas cruzam.

## v0.13.3 — rios do Blender com o mesmo detalhe do jogo

- Correção: a lâmina de água usava a largura molhada da margem (até ~94 m de
  largura no mundo de teste) em vez da largura do leito. Agora usa o leito,
  e o canal escavado ficou mais estreito.
- Alfa dos materiais translúcidos agora é gravado no Principled BSDF e
  exporta no glTF (antes a água saía opaca).
- Novos objetos de detalhe: `OW_Riverbed` (cascalho), `OW_RiverBanks`
  (terra molhada + faixa verde), `OW_RiverFoam` (espuma nas bordas e nas
  corredeiras), `OW_RiverReeds` (juncos e pedras) e `OW_RiverLogs` (troncos).
