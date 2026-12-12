extends RefCounted

# Catálogo de nomenclatura geográfica de Brumaférrea.
# Os IDs técnicos dos marcadores do overworld.glb (settlement_01, poi_001, ...)
# nunca são mostrados ao jogador: este catálogo traduz cada ID para o topônimo
# oficial e, no caso das cidades, para uma descrição curta de exibição.
# A lista canônica também está documentada em docs/nomenclatura_geografica.md;
# ao adicionar um marcador novo no Blender, acrescente a entrada aqui e lá.

const SETTLEMENT_NAMES := {
	"settlement_01": "Espinhal",
	"settlement_02": "Raposeira",
	"settlement_03": "Falcária",
	"settlement_04": "Pedralva",
	"settlement_05": "Várzea da Raposa",
	"settlement_06": "Lobofrio",
	"settlement_07": "Verdevigia",
	"settlement_08": "Dunaforte",
	"settlement_09": "Corval",
	"settlement_10": "Negral",
	"settlement_11": "Serra Rubra",
	"settlement_12": "Prateira",
	"settlement_13": "Penedo Velho",
	"settlement_14": "Barroalto",
	"settlement_15": "Corveira",
	"settlement_16": "Cinzavala",
	"settlement_17": "Vilarégio",
	"settlement_18": "Espinheiral",
	"settlement_19": "Verdevale",
	"settlement_20": "Pouso dos Espinhos",
	"settlement_21": "Raposela",
	"settlement_22": "Ribeira Velha",
	"settlement_23": "Poente",
	"settlement_24": "Brejo dos Lobos",
	"settlement_25": "Solar Velho",
	"settlement_26": "Crista Rubra",
	"settlement_27": "Ponte dos Espinhos",
	"settlement_28": "Feira dos Corvos",
}

const SETTLEMENT_DESCRIPTIONS := {
	"settlement_01": "Povoado cercado por cercas de espinheiros, onde viajantes aprendem cedo a respeitar os limites da terra.",
	"settlement_02": "Aldeia de caçadores e peles, famosa pelas raposas que rondam os quintais ao entardecer.",
	"settlement_03": "Terra de falcoeiros: os sinos das torres marcam o voo das aves de caça sobre os campos.",
	"settlement_04": "Cidade de pedra clara erguida sobre lajes antigas, com ruas que brilham depois da chuva.",
	"settlement_05": "Várzea fértil cortada por canais, onde as raposas disputam os celeiros com os fazendeiros.",
	"settlement_06": "Povoado frio de lenhadores, acostumado ao uivo dos lobos nas noites mais longas do inverno.",
	"settlement_07": "Posto de vigia verdejante que guarda as estradas da floresta e acolhe patrulhas cansadas.",
	"settlement_08": "Fortaleza de dunas e muralhas baixas, construída para resistir ao vento e a quem vem com ele.",
	"settlement_09": "Vale estreito de corvos e sinos, onde cada telhado parece vigiar quem chega.",
	"settlement_10": "Cidade de pedra escura e forjas acesas dia e noite, com cheiro permanente de carvão.",
	"settlement_11": "Povoado serrano de terra avermelhada, famoso pelo pôr do sol que incendeia os cumes.",
	"settlement_12": "Cidade de artesãos da prata, cujas oficinas tilintam do amanhecer ao toque de recolher.",
	"settlement_13": "Aldeia agarrada a um penedo antigo, cheia de escadas, becos e histórias de pedra.",
	"settlement_14": "Povoado de barro e telhas no alto da colina, visível de longe em dias limpos.",
	"settlement_15": "Lugar de corvos e mensageiros, onde notícias chegam antes mesmo dos cavalos.",
	"settlement_16": "Vale cinzento de névoa baixa, onde as chaminés nunca apagam por completo.",
	"settlement_17": "Vila de porte régio, com praça larga, mercado movimentado e guardas de uniforme impecável.",
	"settlement_18": "Aldeia escondida entre espinheirais, difícil de encontrar e ainda mais difícil de deixar.",
	"settlement_19": "Vale verde de pomares e riachos, considerado o celeiro mais generoso da região.",
	"settlement_20": "Parada de estrada entre cercas de espinhos, feita para uma noite de descanso e notícias.",
	"settlement_21": "Pequena aldeia irmã de Raposeira, de casas baixas e quintais cheios de galinhas desconfiadas.",
	"settlement_22": "Povoado ribeirinho de pontes velhas e moinhos, onde o rio dita o ritmo dos dias.",
	"settlement_23": "Cidade do poente, de torres voltadas para o horizonte onde o sol se despede.",
	"settlement_24": "Aldeia de brejo e neblina, onde os lobos são ouvidos muito antes de serem vistos.",
	"settlement_25": "Solar antigo cercado por casas mais novas, como se a aldeia tivesse crescido em volta de uma memória.",
	"settlement_26": "Povoado de crista alta e pedra rubra, ventoso demais para sinos e perfeito para vigias.",
	"settlement_27": "Cidade-ponte sobre o desfiladeiro dos espinhos, passagem obrigatória de caravanas e peregrinos.",
	"settlement_28": "Feira permanente de corvos, mascates e curiosidades, onde quase tudo tem preço e quase nada tem origem clara.",
}

const POI_NAMES := {
	"poi_001": "Acampamento do Vau Seco",
	"poi_002": "Ruínas de Pedrarrasa",
	"poi_003": "Santuário das Sete Pedras",
	"poi_004": "Gruta do Veado",
	"poi_005": "Torre da Vigia Alta",
	"poi_006": "Cripta do Penedo Oco",
	"poi_007": "Ruínas de Vale Morto",
	"poi_008": "Acampamento do Salgueiral",
	"poi_009": "Santuário da Pedra Muda",
	"poi_010": "Torre do Corvo",
	"poi_011": "Cripta de Ossafria",
	"poi_012": "Ruínas de Candeia",
	"poi_013": "Acampamento da Estrada Velha",
	"poi_014": "Gruta das Raízes",
	"poi_015": "Gruta do Eco Fundo",
	"poi_016": "Torre dos Ventos",
	"poi_017": "Ruínas de Vau Cinzento",
	"poi_018": "Santuário da Nascente",
	"poi_019": "Acampamento do Brejo Fundo",
	"poi_020": "Cripta da Boca Fria",
	"poi_021": "Oratório de Pedra Clara",
	"poi_022": "Gruta do Lobo",
	"poi_023": "Catacumba do Rei Esquecido",
	"poi_024": "Torre do Poente",
}

# Designações naturais para marcadores futuros ainda sem topônimo próprio.
# Nunca incluem o número do marcador.
const POI_KIND_FALLBACKS := {
	"dungeon": "Cripta antiga",
	"watchtower": "Torre de vigia",
	"shrine": "Santuário antigo",
	"ruins": "Ruínas antigas",
	"camp": "Acampamento abandonado",
	"mine": "Mina esquecida",
	"grove": "Bosque sagrado",
	"meadow": "Prado florido",
	"forest": "Floresta fechada",
	"cave": "Gruta escura",
	"landmark": "Marco antigo",
}


static func _extract_id(raw: String, prefix: String, width: int) -> String:
	var regex := RegEx.new()
	regex.compile("(?i)%s_(\\d+)" % prefix)
	var found := regex.search(raw)
	if found == null:
		return ""
	return "%s_%0*d" % [prefix, width, int(found.get_string(1))]


static func settlement_id(raw: String) -> String:
	return _extract_id(raw, "settlement", 2)


static func poi_id(raw: String) -> String:
	return _extract_id(raw, "poi", 3)


static func settlement_name(raw: String) -> String:
	var id := settlement_id(raw)
	if id != "":
		return str(SETTLEMENT_NAMES.get(id, "Povoado sem nome"))
	var trimmed := raw.strip_edges()
	if trimmed == "":
		return "Brumaférrea"
	# Já é um nome de exibição (não um ID técnico): devolve como está.
	return trimmed


static func settlement_description(raw: String) -> String:
	var id := settlement_id(raw)
	if id != "" and SETTLEMENT_DESCRIPTIONS.has(id):
		return str(SETTLEMENT_DESCRIPTIONS[id])
	return "Um povoado das terras de Brumaférrea, de gente trabalhadora e estradas poeirentas."


static func poi_name(raw: String, kind: String = "landmark") -> String:
	var id := poi_id(raw)
	if id != "" and POI_NAMES.has(id):
		return str(POI_NAMES[id])
	return str(POI_KIND_FALLBACKS.get(kind, POI_KIND_FALLBACKS["landmark"]))


static func has_settlement(raw: String) -> bool:
	return SETTLEMENT_NAMES.has(settlement_id(raw))


static func has_poi(raw: String) -> bool:
	return POI_NAMES.has(poi_id(raw))
