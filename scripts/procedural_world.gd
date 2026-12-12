extends Node3D

# Mundo procedural de Brumaférrea.
#
# Substitui o overworld.glb (arquivo binário via Git LFS, que chegava
# corrompido/ilegível em algumas máquinas) por um mundo gerado por código
# a partir de uma semente. A mesma semente sempre gera o mesmo mundo, então
# saves, casas, NPCs e missões continuam estáveis entre sessões.
#
# O gerador produz exatamente os contratos que o resto do jogo já espera
# do GLB:
#   - marcadores Node3D: settlement_XX, poi_XXX_<tipo>, inicio_jogador,
#     spawn_<tipo>_N (ver overworld.gd::_collect_markers);
#   - edifícios como MeshInstance3D únicos nomeados
#     proc_settlement_XX_building_NNN_<tipo>, com a fachada no +Z local
#     (ver npc_society.gd::_collect_buildings);
#   - OW_Terrain (terreno), OW_Ocean (nível do mar), OW_Roads,
#     OW_Landmark_XXX_<tipo> e OW_WitchHut.
#
# Tudo é determinístico: nenhum uso de randf() global, só o RNG da semente.

const DEFAULT_SEED := 16983215
const WORLD_HALF := 1800.0
const TERRAIN_STEP := 10.0
const SEA_LEVEL := 0.0
const SETTLEMENT_COUNT := 28
const POI_KINDS := [
	"camp", "ruins", "shrine", "cave", "watchtower", "dungeon",
	"ruins", "camp", "shrine", "watchtower", "dungeon", "ruins",
	"camp", "cave", "cave", "watchtower", "ruins", "shrine",
	"camp", "dungeon", "shrine", "cave", "dungeon", "watchtower",
]

var world_seed: int = DEFAULT_SEED
var settlement_positions: Array[Vector3] = []
var poi_positions: Array[Vector3] = []
var building_count: int = 0

var _rng := RandomNumberGenerator.new()
var _noise_continent := FastNoiseLite.new()
var _noise_detail := FastNoiseLite.new()
var _noise_ridge := FastNoiseLite.new()
var _noise_mountain_mask := FastNoiseLite.new()
var _noise_moisture := FastNoiseLite.new()
# Discos de aplainamento: {pos: Vector2, radius: float, height: float}
var _flat_discs: Array[Dictionary] = []
var _mat_vertex: StandardMaterial3D
var _mat_lantern: StandardMaterial3D
# Rios planejados antes do terreno: o canal é escavado no height_at, então
# terreno, colisão, estradas e vegetação enxergam o mesmo leito.
var _rivers: Array[Dictionary] = []
var _river_segs: Array[Dictionary] = []
var _river_hash: Dictionary = {}  # Vector2i (célula de 64 m) -> Array[int]


func generate(seed_value: int = DEFAULT_SEED) -> void:
	world_seed = seed_value
	_rng.seed = seed_value
	_setup_noise()
	_setup_materials()
	_place_settlements()
	_place_pois()
	_place_witch_hut()
	_plan_rivers()
	_build_terrain()
	_build_ocean()
	_build_roads()
	_build_rivers()
	for i in settlement_positions.size():
		_build_settlement(i)
	for i in poi_positions.size():
		_build_poi(i)
	_build_witch_hut()
	_scatter_vegetation()
	_place_markers()


# ---------- Altura do terreno ----------

func _setup_noise() -> void:
	_noise_continent.seed = world_seed
	_noise_continent.noise_type = FastNoiseLite.TYPE_SIMPLEX_SMOOTH
	_noise_continent.frequency = 0.00045
	_noise_continent.fractal_octaves = 4
	_noise_detail.seed = world_seed + 101
	_noise_detail.frequency = 0.0016
	_noise_detail.fractal_octaves = 3
	_noise_ridge.seed = world_seed + 202
	_noise_ridge.frequency = 0.0009
	_noise_ridge.fractal_type = FastNoiseLite.FRACTAL_RIDGED
	_noise_ridge.fractal_octaves = 4
	_noise_mountain_mask.seed = world_seed + 303
	_noise_mountain_mask.frequency = 0.00028
	_noise_moisture.seed = world_seed + 404
	_noise_moisture.frequency = 0.0007


func raw_height(x: float, z: float) -> float:
	var base := 15.0 + _noise_continent.get_noise_2d(x, z) * 24.0 \
		+ _noise_detail.get_noise_2d(x, z) * 6.0
	var mask := clampf(_noise_mountain_mask.get_noise_2d(x, z) * 1.6, 0.0, 1.0)
	var ridge := maxf(_noise_ridge.get_noise_2d(x, z), 0.0)
	var mountains := ridge * ridge * 95.0 * mask
	var dist := Vector2(x, z).length() / WORLD_HALF
	var edge := smoothstep(0.60, 1.02, dist) * 60.0
	return base + mountains - edge


func _base_height(x: float, z: float) -> float:
	var h := raw_height(x, z)
	for disc in _flat_discs:
		var pos: Vector2 = disc["pos"]
		var radius: float = disc["radius"]
		var dx := x - pos.x
		if dx > radius or dx < -radius:
			continue
		var dz := z - pos.y
		if dz > radius or dz < -radius:
			continue
		var d := sqrt(dx * dx + dz * dz)
		if d < radius:
			var t := smoothstep(radius * 0.55, radius, d)
			h = lerpf(float(disc["height"]), h, t)
	return h


func height_at(x: float, z: float) -> float:
	var h := _base_height(x, z)
	if _river_segs.is_empty():
		return h
	# Escavação do canal: leito fundo no meio, margem suave até a planície.
	for seg_idx in _river_candidates(x, z):
		var seg: Dictionary = _river_segs[seg_idx]
		var a: Vector2 = seg["a"]
		var ab: Vector2 = seg["b"] - a
		var l2 := ab.length_squared()
		var t := 0.0
		if l2 > 0.0:
			t = clampf((Vector2(x, z) - a).dot(ab) / l2, 0.0, 1.0)
		var dist := Vector2(x, z).distance_to(a + ab * t)
		var half := lerpf(float(seg["half_a"]), float(seg["half_b"]), t)
		var bank_r := half + 14.0
		if dist >= bank_r:
			continue
		var bed := lerpf(float(seg["bed_a"]), float(seg["bed_b"]), t)
		if dist <= half:
			var edge := dist / maxf(half, 0.01)
			h = minf(h, bed + edge * edge * 0.45)
		else:
			var bt := smoothstep(half, bank_r, dist)
			h = minf(h, lerpf(bed + 0.45, h, bt))
	return h


func _river_candidates(x: float, z: float) -> Array:
	# Segmentos são inseridos com folga de 32 m (> raio da margem), então a
	# célula do próprio ponto já contém tudo que pode afetar a altura ali.
	var cell := Vector2i(floori(x / 64.0), floori(z / 64.0))
	return _river_hash.get(cell, [])


# Distância ao rio mais próximo + meia-largura e nível da água ali.
# Retorna Vector3(dist, half, water_y); dist enorme quando não há rio perto.
func _river_info(x: float, z: float) -> Vector3:
	var best := Vector3(1e9, 0.0, 0.0)
	if _river_segs.is_empty():
		return best
	for seg_idx in _river_candidates(x, z):
		var seg: Dictionary = _river_segs[seg_idx]
		var a: Vector2 = seg["a"]
		var ab: Vector2 = seg["b"] - a
		var l2 := ab.length_squared()
		var t := 0.0
		if l2 > 0.0:
			t = clampf((Vector2(x, z) - a).dot(ab) / l2, 0.0, 1.0)
		var dist := Vector2(x, z).distance_to(a + ab * t)
		if dist < best.x:
			best = Vector3(dist,
				lerpf(float(seg["half_a"]), float(seg["half_b"]), t),
				lerpf(float(seg["water_a"]), float(seg["water_b"]), t))
	return best


func _slope_at(x: float, z: float) -> float:
	var e := 18.0
	var dx := raw_height(x + e, z) - raw_height(x - e, z)
	var dz := raw_height(x, z + e) - raw_height(x, z - e)
	return Vector2(dx, dz).length() / (2.0 * e)


# ---------- Posicionamento de cidades e POIs ----------

func _place_settlements() -> void:
	# Grade 6x5 com jitter: garante distância mínima entre cidades e
	# cobertura do mapa inteiro, como no mundo original.
	var cells: Array[Vector2] = []
	for row in 5:
		for col in 6:
			cells.append(Vector2(
				-1500.0 + col * 500.0 + 250.0,
				-1400.0 + row * 560.0 + 280.0))
	# Embaralha com o RNG da semente (Fisher-Yates).
	for i in range(cells.size() - 1, 0, -1):
		var j := _rng.randi_range(0, i)
		var tmp := cells[i]
		cells[i] = cells[j]
		cells[j] = tmp
	for i in SETTLEMENT_COUNT:
		var center := cells[i]
		var best := center
		var best_score := -1e9
		for _try in 90:
			var p := center + Vector2(
				_rng.randf_range(-160.0, 160.0),
				_rng.randf_range(-170.0, 170.0))
			var h := raw_height(p.x, p.y)
			if h < 4.0 or h > 42.0:
				continue
			var score := -absf(h - 16.0) * 2.0 - _slope_at(p.x, p.y) * 260.0 \
				+ _noise_moisture.get_noise_2d(p.x, p.y) * 4.0
			if score > best_score:
				best_score = score
				best = p
		if best_score <= -1e8:
			# Célula de canto pode cair no mar: procura terra firme em raio
			# crescente, respeitando distância mínima das cidades já postas.
			for _try in 600:
				var p := center + Vector2(
					_rng.randf_range(-470.0, 470.0),
					_rng.randf_range(-470.0, 470.0))
				if absf(p.x) > 1580.0 or absf(p.y) > 1580.0:
					continue
				var h := raw_height(p.x, p.y)
				if h < 4.0 or h > 42.0:
					continue
				var too_close := false
				for placed_city in settlement_positions:
					if Vector2(placed_city.x, placed_city.z).distance_to(p) < 300.0:
						too_close = true
						break
				if too_close:
					continue
				var score := -absf(h - 16.0) * 2.0 - _slope_at(p.x, p.y) * 260.0 \
					- center.distance_to(p) * 0.05
				if score > best_score:
					best_score = score
					best = p
		var target_h := clampf(raw_height(best.x, best.y), 5.0, 38.0)
		settlement_positions.append(Vector3(best.x, target_h, best.y))
		_flat_discs.append({"pos": best, "radius": 150.0, "height": target_h})


func _place_pois() -> void:
	for i in POI_KINDS.size():
		var kind: String = POI_KINDS[i]
		var best := Vector2.ZERO
		var best_score := -1e9
		for _try in 220:
			var p := Vector2(
				_rng.randf_range(-1550.0, 1550.0),
				_rng.randf_range(-1550.0, 1550.0))
			var h := raw_height(p.x, p.y)
			if h < 3.5 or h > 65.0:
				continue
			var ok := true
			for s in settlement_positions:
				if Vector2(s.x, s.z).distance_to(p) < 210.0:
					ok = false
					break
			if not ok:
				continue
			for q in poi_positions:
				if Vector2(q.x, q.z).distance_to(p) < 250.0:
					ok = false
					break
			if not ok:
				continue
			var score := _rng.randf() * 10.0
			if kind in ["cave", "dungeon", "watchtower"]:
				score += h * 0.35
			if kind in ["camp", "shrine"]:
				score -= absf(h - 14.0) * 0.4
			if score > best_score:
				best_score = score
				best = p
		var target_h := clampf(raw_height(best.x, best.y), 4.0, 60.0)
		poi_positions.append(Vector3(best.x, target_h, best.y))
		_flat_discs.append({"pos": best, "radius": 70.0, "height": target_h})


# ---------- Terreno, oceano, estradas, rios ----------

func _terrain_color(x: float, z: float, h: float, slope: float) -> Color:
	var moisture := _noise_moisture.get_noise_2d(x, z) * 0.5 + 0.5
	var c: Color
	if h < 1.2:
		c = Color(0.76, 0.70, 0.50)  # areia
	elif h < 34.0:
		c = Color(0.42, 0.55, 0.22).lerp(Color(0.15, 0.36, 0.17), moisture)
		var patch := _noise_detail.get_noise_2d(x * 0.35, z * 0.35) * 0.5 + 0.5
		c = c.lerp(Color(0.55, 0.52, 0.26), patch * 0.28)
	elif h < 58.0:
		c = Color(0.42, 0.44, 0.30).lerp(Color(0.30, 0.34, 0.24), moisture)
	else:
		c = Color(0.48, 0.46, 0.44)
	if slope > 0.55:
		c = c.lerp(Color(0.45, 0.42, 0.40), clampf((slope - 0.55) * 1.6, 0.0, 0.85))
	if h > 78.0:
		c = c.lerp(Color(0.92, 0.94, 0.97), clampf((h - 78.0) / 18.0, 0.0, 1.0))
	# Margem do rio: cascalho molhado no leito, terra úmida escura na borda.
	var rinfo := _river_info(x, z)
	if rinfo.x < rinfo.y + 11.0 and h < rinfo.z + 3.2:
		var gravel := Color(0.48, 0.44, 0.37).lerp(Color(0.34, 0.36, 0.30),
				_noise_detail.get_noise_2d(x * 0.8, z * 0.8) * 0.5 + 0.5)
		var wet := Color(0.30, 0.28, 0.19)
		if rinfo.x <= rinfo.y + 1.5:
			c = gravel
		else:
			var wt := smoothstep(rinfo.y + 1.5, rinfo.y + 11.0, rinfo.x)
			c = wet.lerp(c, wt)
	var jitter := 0.94 + _noise_detail.get_noise_2d(x * 3.1, z * 3.1) * 0.06
	return Color(c.r * jitter, c.g * jitter, c.b * jitter)


func _build_terrain() -> void:
	var n := int(WORLD_HALF * 2.0 / TERRAIN_STEP)
	var heights := PackedFloat32Array()
	heights.resize((n + 1) * (n + 1))
	for j in n + 1:
		for i in n + 1:
			var x := -WORLD_HALF + i * TERRAIN_STEP
			var z := -WORLD_HALF + j * TERRAIN_STEP
			heights[j * (n + 1) + i] = height_at(x, z)
	var colors: Array[Color] = []
	colors.resize((n + 1) * (n + 1))
	for j in n + 1:
		for i in n + 1:
			var x := -WORLD_HALF + i * TERRAIN_STEP
			var z := -WORLD_HALF + j * TERRAIN_STEP
			var hx := heights[j * (n + 1) + mini(i + 1, n)] - heights[j * (n + 1) + maxi(i - 1, 0)]
			var hz := heights[mini(j + 1, n) * (n + 1) + i] - heights[maxi(j - 1, 0) * (n + 1) + i]
			var slope := Vector2(hx, hz).length() / (2.0 * TERRAIN_STEP)
			colors[j * (n + 1) + i] = _terrain_color(x, z, heights[j * (n + 1) + i], slope)
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	for j in n:
		for i in n:
			var x0 := -WORLD_HALF + i * TERRAIN_STEP
			var z0 := -WORLD_HALF + j * TERRAIN_STEP
			var a := Vector3(x0, heights[j * (n + 1) + i], z0)
			var b := Vector3(x0 + TERRAIN_STEP, heights[j * (n + 1) + i + 1], z0)
			var c := Vector3(x0 + TERRAIN_STEP, heights[(j + 1) * (n + 1) + i + 1], z0 + TERRAIN_STEP)
			var d := Vector3(x0, heights[(j + 1) * (n + 1) + i], z0 + TERRAIN_STEP)
			var ca := colors[j * (n + 1) + i]
			var cb := colors[j * (n + 1) + i + 1]
			var cc := colors[(j + 1) * (n + 1) + i + 1]
			var cd := colors[(j + 1) * (n + 1) + i]
			for pair in [[a, ca], [b, cb], [d, cd], [b, cb], [c, cc], [d, cd]]:
				st.set_color(pair[1])
				st.add_vertex(pair[0])
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	var mi := MeshInstance3D.new()
	mi.name = "OW_Terrain"
	mi.mesh = mesh
	mi.set_meta("skip_collision", true)
	add_child(mi)
	# Colisão por heightmap: muito mais barata que trimesh de 115 mil triângulos.
	var shape := HeightMapShape3D.new()
	shape.map_width = n + 1
	shape.map_depth = n + 1
	shape.map_data = heights
	var body := StaticBody3D.new()
	body.name = "OW_TerrainCollision"
	var col := CollisionShape3D.new()
	col.shape = shape
	col.scale = Vector3(TERRAIN_STEP, 1.0, TERRAIN_STEP)
	body.add_child(col)
	add_child(body)



func _build_ocean() -> void:
	var mi := MeshInstance3D.new()
	mi.name = "OW_Ocean"
	var plane := PlaneMesh.new()
	plane.size = Vector2(WORLD_HALF * 3.2, WORLD_HALF * 3.2)
	mi.mesh = plane
	var mat := StandardMaterial3D.new()
	mat.albedo_color = Color(0.10, 0.28, 0.45, 0.82)
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.roughness = 0.25
	mi.material_override = mat
	mi.position.y = SEA_LEVEL
	add_child(mi)


func _ribbon(points: Array[Vector3], width: float, color: Color, lift: float, min_y: float) -> ArrayMesh:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	_ribbon_into(st, points, width, color, lift, min_y)
	st.generate_normals()
	var mesh := st.commit()
	if mesh != null and mesh.get_surface_count() > 0:
		mesh.surface_set_material(0, _mat_vertex)
	return mesh


func _ribbon_into(st: SurfaceTool, points: Array[Vector3], width: float, color: Color, lift: float, min_y: float) -> void:
	for i in points.size() - 1:
		var p0 := points[i]
		var p1 := points[i + 1]
		var dir := (p1 - p0)
		dir.y = 0.0
		if dir.length_squared() < 0.01:
			continue
		dir = dir.normalized()
		var side := Vector3(-dir.z, 0.0, dir.x) * width * 0.5
		var y0 := maxf(height_at(p0.x, p0.z), min_y) + lift
		var y1 := maxf(height_at(p1.x, p1.z), min_y) + lift
		var r0 := _river_info(p0.x, p0.z)
		var r1 := _river_info(p1.x, p1.z)
		if r0.x < r0.y + 7.0:
			y0 = maxf(y0, r0.z + 2.1)
		if r1.x < r1.y + 7.0:
			y1 = maxf(y1, r1.z + 2.1)
		var a := Vector3(p0.x, y0, p0.z) - side
		var b := Vector3(p0.x, y0, p0.z) + side
		var c := Vector3(p1.x, y1, p1.z) + side
		var d := Vector3(p1.x, y1, p1.z) - side
		for p in [a, d, b, b, d, c]:
			st.set_color(color)
			st.add_vertex(p)


func _build_roads() -> void:
	# Árvore geradora mínima (Prim) ligando as 28 cidades + algumas
	# ligações extras entre vizinhas, para a rede não ser um fio único.
	var edges: Array[Vector2i] = []
	var in_tree: Array[bool] = []
	in_tree.resize(settlement_positions.size())
	in_tree[0] = true
	for _step in settlement_positions.size() - 1:
		var best_d := 1e18
		var best_pair := Vector2i.ZERO
		for a in settlement_positions.size():
			if not in_tree[a]:
				continue
			for b in settlement_positions.size():
				if in_tree[b]:
					continue
				var d := settlement_positions[a].distance_squared_to(settlement_positions[b])
				if d < best_d:
					best_d = d
					best_pair = Vector2i(a, b)
		edges.append(best_pair)
		in_tree[best_pair.y] = true
	for a in settlement_positions.size():
		var nearest := -1
		var nearest_d := 1e18
		for b in settlement_positions.size():
			if a == b:
				continue
			var d := settlement_positions[a].distance_squared_to(settlement_positions[b])
			if d < nearest_d:
				nearest_d = d
				nearest = b
		var pair := Vector2i(mini(a, nearest), maxi(a, nearest))
		if not edges.has(pair):
			edges.append(pair)
	var mi := MeshInstance3D.new()
	mi.name = "OW_Roads"
	var road_polylines: Array = []
	var road_st := SurfaceTool.new()
	road_st.begin(Mesh.PRIMITIVE_TRIANGLES)
	for e in edges:
		var from := settlement_positions[e.x]
		var to := settlement_positions[e.y]
		var length := Vector2(from.x, from.z).distance_to(Vector2(to.x, to.z))
		var segments := maxi(2, int(length / 26.0))
		var points: Array[Vector3] = []
		# Curva suave: ponto de controle deslocado perpendicularmente.
		var mid := (from + to) * 0.5
		var perp := Vector3(-(to.z - from.z), 0.0, to.x - from.x).normalized()
		mid += perp * _rng.randf_range(-0.14, 0.14) * length
		for s in segments + 1:
			var t := float(s) / float(segments)
			var p := from.lerp(mid, t).lerp(mid.lerp(to, t), t)
			points.append(Vector3(p.x, 0.0, p.z))
		road_polylines.append(points)
		_ribbon_into(road_st, points, 5.5, Color(0.55, 0.45, 0.32), 0.18, SEA_LEVEL + 0.25)
	road_st.generate_normals()
	var combined := road_st.commit()
	combined.surface_set_material(0, _mat_vertex)
	mi.mesh = combined
	mi.set_meta("skip_collision", true)
	add_child(mi)
	_build_bridges(road_polylines)


func _build_bridges(road_polylines: Array) -> void:
	# Ponte de pedra onde a estrada cruza um rio: tabuleiro, parapeitos e
	# pilares dentro d'água. Sem isso a estrada simplesmente mergulhava.
	if _river_segs.is_empty():
		return
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var placed: Array[Vector2] = []
	var stone := Color(0.52, 0.50, 0.46)
	var stone_dark := Color(0.42, 0.40, 0.37)
	var wood := Color(0.45, 0.33, 0.21)
	for points in road_polylines:
		for i in points.size() - 1:
			var a := Vector2(points[i].x, points[i].z)
			var b := Vector2(points[i + 1].x, points[i + 1].z)
			var mid := (a + b) * 0.5
			var info := _river_info(mid.x, mid.y)
			if info.x > info.y + 2.0:
				continue
			if placed.any(func(q: Vector2) -> bool: return q.distance_to(mid) < 55.0):
				continue
			placed.append(mid)
			var dir := (b - a).normalized()
			var side := Vector2(-dir.y, dir.x)
			var deck_y := info.z + 2.3
			var half_len := info.y + 7.5
			var half_w := 3.4
			# Tabuleiro.
			_box_rot(st, mid, dir, side, half_len, half_w, deck_y - 0.55, deck_y, wood)
			# Parapeitos de pedra.
			for sgn in [-1.0, 1.0]:
				var rail_center: Vector2 = mid + side * float(sgn) * (half_w - 0.25)
				_box_rot(st, rail_center, dir, side, half_len, 0.28, deck_y, deck_y + 0.95, stone)
				for post_t in [-0.85, -0.3, 0.3, 0.85]:
					var post: Vector2 = rail_center + dir * float(post_t) * half_len
					_box_rot(st, post, dir, side, 0.34, 0.34, deck_y, deck_y + 1.25, stone_dark)
			# Pilares nas margens e no meio do canal.
			for pier_t in [-0.72, 0.0, 0.72]:
				var pier: Vector2 = mid + dir * float(pier_t) * half_len
				_box_rot(st, pier, dir, side, 0.8, half_w * 0.8,
						info.z - 2.2, deck_y - 0.5, stone_dark)
	if placed.is_empty():
		return
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	var mi := MeshInstance3D.new()
	mi.name = "OW_Bridges"
	mi.mesh = mesh
	mi.set_meta("skip_collision", true)
	add_child(mi)


func _box_rot(st: SurfaceTool, center: Vector2, dir: Vector2, side: Vector2,
		half_len: float, half_w: float, y0: float, y1: float, color: Color) -> void:
	var corners: Array[Vector3] = []
	for sy in [y0, y1]:
		for sl in [-1.0, 1.0]:
			for sw in [-1.0, 1.0]:
				var q: Vector2 = center + dir * float(sl) * half_len + side * float(sw) * half_w
				corners.append(Vector3(q.x, float(sy), q.y))
	# corners: 0..3 base (-,-),(-,+),(+,-),(+,+); 4..7 topo idem
	var faces := [[4, 5, 7, 6], [0, 2, 3, 1], [0, 1, 5, 4],
			[2, 6, 7, 3], [1, 3, 7, 5], [0, 4, 6, 2]]
	for f in faces:
		_quad(st, corners[f[0]], corners[f[1]], corners[f[2]], corners[f[3]], color)


# ---------- Rios detalhados ----------
# Planejamento: nascentes em terreno alto, descida pelo gradiente com
# momento e meandros, afluentes que deságuam nos rios principais. O canal é
# escavado no height_at (leito + margens), a água é uma malha com seção
# transversal e shader de correnteza, e as margens ganham cascalho, terra
# molhada, juncos, pedras, troncos, bancos de areia e espuma nas corredeiras.

func _plan_rivers() -> void:
	_rivers.clear()
	_river_segs.clear()
	_river_hash.clear()
	var sources: Array[Vector2] = []
	for _attempt in 900:
		if _rivers.size() >= 5:
			break
		var p := Vector2(_rng.randf_range(-1450.0, 1450.0), _rng.randf_range(-1450.0, 1450.0))
		var h := raw_height(p.x, p.y)
		if h < 25.0 or h > 60.0:
			continue
		if sources.any(func(q: Vector2) -> bool: return q.distance_to(p) < 420.0):
			continue
		if settlement_positions.any(func(s: Vector3) -> bool:
				return Vector2(s.x, s.z).distance_to(p) < 260.0):
			continue
		var path := _descend_river(p, false)
		if path.size() < 32:
			continue
		sources.append(p)
		_register_river(path, 1.7, 6.8)
	# Afluentes: nascem perto de um rio principal e deságuam nele.
	var mains := _rivers.size()
	for _attempt in 400:
		if _rivers.size() >= mains + 4 or mains == 0:
			break
		var main: Dictionary = _rivers[_rng.randi_range(0, mains - 1)]
		var pts: Array = main["points"]
		var anchor: Vector2 = pts[_rng.randi_range(pts.size() / 4, pts.size() * 3 / 4)]
		var ang := _rng.randf() * TAU
		var p := anchor + Vector2(cos(ang), sin(ang)) * _rng.randf_range(520.0, 920.0)
		if absf(p.x) > 1520.0 or absf(p.y) > 1520.0:
			continue
		var h := raw_height(p.x, p.y)
		if h < 21.0 or h > 60.0:
			continue
		if sources.any(func(q: Vector2) -> bool: return q.distance_to(p) < 380.0):
			continue
		var path := _descend_river(p, true)
		if path.size() < 26:
			continue
		sources.append(p)
		_register_river(path, 1.2, 3.4)


func _descend_river(start: Vector2, join_existing: bool) -> Array[Vector2]:
	var points: Array[Vector2] = []
	var current := start
	var dir := Vector2.ZERO
	var phase := _rng.randf() * TAU
	var visited := {}
	for step in 240:
		points.append(current)
		var h := _base_height(current.x, current.y)
		if h < SEA_LEVEL + 1.0:
			break
		# Anti-loop: bacia fechada não vira rio em espiral infinita.
		var cell := Vector2i(floori(current.x / 56.0), floori(current.y / 56.0))
		if visited.has(cell) and step - int(visited[cell]) > 24:
			break
		if not visited.has(cell):
			visited[cell] = step
		if join_existing and step > 12 and _river_info(current.x, current.y).x < 20.0:
			break
		var e := 16.0
		var grad := Vector2(
			_base_height(current.x + e, current.y) - _base_height(current.x - e, current.y),
			_base_height(current.x, current.y + e) - _base_height(current.x, current.y - e))
		if grad.length() < 0.002:
			break
		var downhill := -grad.normalized()
		# Momento + meandro senoidal: o rio serpenteia em vez de descer reto.
		var meander := Vector2(-downhill.y, downhill.x) * sin(step * 0.32 + phase) * 0.42
		# Em terreno baixo e plano, mistura a direção da costa para o rio
		# terminar no mar em vez de vagar pela planície.
		var coast := current.normalized() if current.length() > 60.0 else Vector2.ZERO
		var coast_weight := clampf((14.0 - h) / 14.0, 0.0, 0.75)
		var wanted := (downhill + meander + coast * coast_weight).normalized()
		if dir == Vector2.ZERO:
			dir = wanted
		dir = dir.lerp(wanted, 0.38).normalized()
		# Repulsão suave das cidades: rio passa perto, não atravessa a praça.
		for s in settlement_positions:
			var away := current - Vector2(s.x, s.z)
			var d := away.length()
			if d > 1.0 and d < 190.0:
				dir = (dir + away.normalized() * (1.0 - d / 190.0) * 1.6).normalized()
		var next := current + dir * 16.0
		# Se o passo sobe demais, tenta girar procurando a descida.
		if _base_height(next.x, next.y) > h + 1.6:
			var found := false
			for turn in [0.5, -0.5, 1.0, -1.0, 1.6, -1.6]:
				var cand_dir := dir.rotated(turn)
				var cand := current + cand_dir * 16.0
				if _base_height(cand.x, cand.y) <= h + 0.6:
					dir = cand_dir
					next = cand
					found = true
					break
			if not found:
				break
		current = next
		if current.length() > WORLD_HALF * 0.99:
			break
	# Suaviza (Chaikin) e reamostra a cada ~14 m.
	for _pass in 2:
		if points.size() < 3:
			break
		var smoothed: Array[Vector2] = [points[0]]
		for i in points.size() - 1:
			smoothed.append(points[i].lerp(points[i + 1], 0.25))
			smoothed.append(points[i].lerp(points[i + 1], 0.75))
		smoothed.append(points[points.size() - 1])
		points = smoothed
	var resampled: Array[Vector2] = []
	var acc := 0.0
	for i in points.size():
		if i == 0 or i == points.size() - 1:
			resampled.append(points[i])
			acc = 0.0
			continue
		acc += points[i].distance_to(points[i - 1])
		if acc >= 14.0:
			resampled.append(points[i])
			acc = 0.0
	return resampled


func _register_river(points: Array[Vector2], half_start: float, half_end: float) -> void:
	var widths := PackedFloat32Array()
	var beds := PackedFloat32Array()
	var waters := PackedFloat32Array()
	var prev_bed := 1e9
	var prev_water := 1e9
	var total := 0.0
	for i in points.size() - 1:
		total += points[i].distance_to(points[i + 1])
	var travelled := 0.0
	for i in points.size():
		if i > 0:
			travelled += points[i].distance_to(points[i - 1])
		var f := travelled / maxf(total, 1.0)
		var variation := 1.0 + _noise_detail.get_noise_2d(points[i].x * 0.6, points[i].y * 0.6) * 0.22
		var half := lerpf(half_start, half_end, pow(f, 0.65)) * variation
		var ground := _base_height(points[i].x, points[i].y)
		var depth := 1.35 + half * 0.24
		var bed := minf(prev_bed - 0.02, ground - depth)
		var water := minf(prev_water - 0.015, bed + depth * 0.62)
		if ground < 3.0:
			water = lerpf(water, SEA_LEVEL + 0.06, clampf((3.0 - ground) / 3.0, 0.0, 1.0))
			bed = minf(bed, water - 0.7)
		prev_bed = bed
		prev_water = water
		widths.append(half)
		beds.append(bed)
		waters.append(water)
	var river := {"points": points, "widths": widths, "beds": beds,
			"waters": waters, "length": total}
	_rivers.append(river)
	for i in points.size() - 1:
		var seg := {"a": points[i], "b": points[i + 1],
			"half_a": widths[i], "half_b": widths[i + 1],
			"bed_a": beds[i], "bed_b": beds[i + 1],
			"water_a": waters[i], "water_b": waters[i + 1]}
		var idx := _river_segs.size()
		_river_segs.append(seg)
		var lo := Vector2(minf(points[i].x, points[i + 1].x), minf(points[i].y, points[i + 1].y)) - Vector2(32, 32)
		var hi := Vector2(maxf(points[i].x, points[i + 1].x), maxf(points[i].y, points[i + 1].y)) + Vector2(32, 32)
		for cx in range(floori(lo.x / 64.0), floori(hi.x / 64.0) + 1):
			for cz in range(floori(lo.y / 64.0), floori(hi.y / 64.0) + 1):
				var key := Vector2i(cx, cz)
				if not _river_hash.has(key):
					_river_hash[key] = []
				_river_hash[key].append(idx)


func _build_rivers() -> void:
	if _rivers.is_empty():
		return
	var water_verts := PackedVector3Array()
	var water_uvs := PackedVector2Array()
	var water_indices := PackedInt32Array()
	var bed_st := SurfaceTool.new()
	bed_st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var bank_st := SurfaceTool.new()
	bank_st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var foam_st := SurfaceTool.new()
	foam_st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var reed_transforms: Array[Transform3D] = []
	var rock_transforms: Array[Transform3D] = []
	var log_transforms: Array[Transform3D] = []
	var lily_transforms: Array[Transform3D] = []
	var bar_transforms: Array[Transform3D] = []
	var rng := RandomNumberGenerator.new()
	rng.seed = world_seed + 777
	var across := [-1.0, -0.66, -0.33, 0.0, 0.33, 0.66, 1.0]
	for river in _rivers:
		var points: Array = river["points"]
		var widths: PackedFloat32Array = river["widths"]
		var beds: PackedFloat32Array = river["beds"]
		var waters: PackedFloat32Array = river["waters"]
		var base_idx := water_verts.size()
		var travelled := 0.0
		for i in points.size():
			var p: Vector2 = points[i]
			if i > 0:
				travelled += p.distance_to(points[i - 1])
			var tangent: Vector2
			if i == 0:
				tangent = (points[1] - p).normalized()
			elif i == points.size() - 1:
				tangent = (p - points[i - 1]).normalized()
			else:
				tangent = (points[i + 1] - points[i - 1]).normalized()
			var side := Vector2(-tangent.y, tangent.x)
			var half := widths[i]
			# Água: seção transversal com leve abaulamento no meio.
			for k in across.size():
				var off: float = across[k]
				var wp := p + side * off * half * 0.94
				var wy := waters[i] + (1.0 - off * off) * 0.07
				water_verts.append(Vector3(wp.x, wy, wp.y))
				water_uvs.append(Vector2((off + 1.0) * 0.5, travelled / 12.0))
			if i > 0:
				var row := base_idx + i * across.size()
				var prev := row - across.size()
				for k in across.size() - 1:
					water_indices.append_array([prev + k, row + k, prev + k + 1,
							prev + k + 1, row + k, row + k + 1])
			# Leito de cascalho sob a água + faixa de terra molhada nas margens.
			if i > 0:
				var pp: Vector2 = points[i - 1]
				var ptangent := (p - pp).normalized()
				var pside := Vector2(-ptangent.y, ptangent.x)
				_river_band(bed_st, pp, pside, widths[i - 1], beds[i - 1],
						p, side, half, beds[i], -1.22, 1.22, rng)
				_river_bank(bank_st, pp, pside, widths[i - 1], p, side, half, -1.0)
				_river_bank(bank_st, pp, pside, widths[i - 1], p, side, half, 1.0)
				# Corredeira: queda forte vira espuma atravessando o canal.
				var drop := waters[i - 1] - waters[i]
				var seg_len := p.distance_to(pp)
				if drop / maxf(seg_len, 1.0) > 0.016 and rng.randf() < 0.8:
					_river_foam(foam_st, pp.lerp(p, 0.5), side, tangent, half * 0.9, waters[i] + 0.09, rng)
			# Detalhes de margem espaçados ao longo do curso.
			if i % 2 == 0:
				_river_details(rng, p, side, tangent, half, waters[i],
						reed_transforms, rock_transforms, log_transforms,
						lily_transforms, bar_transforms)
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = water_verts
	arrays[Mesh.ARRAY_TEX_UV] = water_uvs
	arrays[Mesh.ARRAY_INDEX] = water_indices
	var normals := PackedVector3Array()
	normals.resize(water_verts.size())
	normals.fill(Vector3.UP)
	arrays[Mesh.ARRAY_NORMAL] = normals
	var water_mesh := ArrayMesh.new()
	water_mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	var water_mat := ShaderMaterial.new()
	water_mat.shader = preload("res://shaders/procedural_river.gdshader")
	water_mesh.surface_set_material(0, water_mat)
	var water_mi := MeshInstance3D.new()
	water_mi.name = "OW_RiverWater"
	water_mi.mesh = water_mesh
	water_mi.set_meta("skip_collision", true)
	add_child(water_mi)
	_add_river_surface("OW_Riverbed", bed_st)
	_add_river_surface("OW_RiverBanks", bank_st)
	var foam_mesh := foam_st.commit()
	if foam_mesh != null and foam_mesh.get_surface_count() > 0:
		var foam_mat := StandardMaterial3D.new()
		foam_mat.vertex_color_use_as_albedo = true
		foam_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		foam_mat.roughness = 0.6
		foam_mesh.surface_set_material(0, foam_mat)
		var foam_mi := MeshInstance3D.new()
		foam_mi.name = "OW_RiverFoam"
		foam_mi.mesh = foam_mesh
		foam_mi.set_meta("skip_collision", true)
		add_child(foam_mi)
	_add_multimesh("OW_Reeds", _reed_mesh(), reed_transforms)
	_add_multimesh("OW_RiverRocks", _rock_mesh(), rock_transforms)
	_add_multimesh("OW_RiverLogs", _log_mesh(), log_transforms)
	_add_multimesh("OW_LilyPads", _lily_mesh(), lily_transforms)
	_add_multimesh("OW_SandBars", _sand_bar_mesh(), bar_transforms)


func _add_river_surface(node_name: String, st: SurfaceTool) -> void:
	st.generate_normals()
	var mesh := st.commit()
	if mesh == null or mesh.get_surface_count() == 0:
		return
	mesh.surface_set_material(0, _mat_vertex)
	var mi := MeshInstance3D.new()
	mi.name = node_name
	mi.mesh = mesh
	mi.set_meta("skip_collision", true)
	add_child(mi)


func _river_band(st: SurfaceTool, pa: Vector2, side_a: Vector2, half_a: float, bed_a: float,
		pb: Vector2, side_b: Vector2, half_b: float, bed_b: float,
		off0: float, off1: float, rng: RandomNumberGenerator) -> void:
	var steps := [-1.22, -0.7, 0.0, 0.7, 1.22]
	for k in steps.size() - 1:
		var o0: float = steps[k]
		var o1: float = steps[k + 1]
		var quad := [
			Vector3(pa.x + side_a.x * o0 * half_a, bed_a + 0.05 + o0 * o0 * 0.4, pa.y + side_a.y * o0 * half_a),
			Vector3(pb.x + side_b.x * o0 * half_b, bed_b + 0.05 + o0 * o0 * 0.4, pb.y + side_b.y * o0 * half_b),
			Vector3(pb.x + side_b.x * o1 * half_b, bed_b + 0.05 + o1 * o1 * 0.4, pb.y + side_b.y * o1 * half_b),
			Vector3(pa.x + side_a.x * o1 * half_a, bed_a + 0.05 + o1 * o1 * 0.4, pa.y + side_a.y * o1 * half_a),
		]
		var tone := rng.randf_range(0.82, 1.12)
		var algae := clampf(absf(o0) - 0.4, 0.0, 1.0)
		var color := Color(0.46 * tone, 0.42 * tone, 0.34 * tone).lerp(
				Color(0.24, 0.34, 0.22), algae * 0.55)
		for v in [quad[0], quad[1], quad[3], quad[1], quad[2], quad[3]]:
			st.set_color(color)
			st.add_vertex(v)


func _river_bank(st: SurfaceTool, pa: Vector2, side_a: Vector2, half_a: float,
		pb: Vector2, side_b: Vector2, half_b: float, sign_side: float) -> void:
	# Faixa de terra molhada do espelho d'água até a planície, colada no terreno.
	var offs := [0.92, 1.25, 1.8, 2.6]
	for k in offs.size() - 1:
		var o0: float = offs[k] * sign_side
		var o1: float = offs[k + 1] * sign_side
		var pts2d := [pa + side_a * o0 * half_a, pb + side_b * o0 * half_b,
				pb + side_b * o1 * half_b, pa + side_a * o1 * half_a]
		var quad: Array[Vector3] = []
		for q in pts2d:
			quad.append(Vector3(q.x, height_at(q.x, q.y) + 0.07, q.y))
		var color := Color(0.32, 0.29, 0.20).lerp(Color(0.36, 0.42, 0.22),
				float(k) / float(offs.size() - 1))
		var order := [0, 1, 3, 1, 2, 3] if sign_side > 0.0 else [0, 3, 1, 1, 3, 2]
		for idx in order:
			st.set_color(color)
			st.add_vertex(quad[idx])


func _river_foam(st: SurfaceTool, center: Vector2, side: Vector2, tangent: Vector2,
		half: float, y: float, rng: RandomNumberGenerator) -> void:
	for _patch in rng.randi_range(2, 4):
		var off := rng.randf_range(-0.75, 0.75) * half
		var c := center + side * off + tangent * rng.randf_range(-3.0, 3.0)
		var r := rng.randf_range(0.8, 2.0)
		var color := Color(0.88, 0.93, 0.93, rng.randf_range(0.25, 0.55))
		# Mancha alongada na direção da correnteza.
		var corners := [c - side * r - tangent * r * 1.8, c + side * r - tangent * r * 1.8,
				c + side * r + tangent * r * 1.8, c - side * r + tangent * r * 1.8]
		for idx in [0, 1, 3, 1, 2, 3]:
			st.set_color(color)
			st.set_normal(Vector3.UP)
			st.add_vertex(Vector3(corners[idx].x, y, corners[idx].y))


func _river_details(rng: RandomNumberGenerator, p: Vector2, side: Vector2,
		tangent: Vector2, half: float, water_y: float,
		reeds: Array[Transform3D], rocks: Array[Transform3D],
		logs: Array[Transform3D], lilies: Array[Transform3D],
		bars: Array[Transform3D]) -> void:
	var roll := rng.randf()
	if roll < 0.34:
		# Touceira de juncos na linha d'água.
		var sgn := 1.0 if rng.randf() < 0.5 else -1.0
		for _tuft in rng.randi_range(2, 5):
			var q := p + side * sgn * half * rng.randf_range(0.88, 1.12) \
					+ tangent * rng.randf_range(-5.0, 5.0)
			var sc := rng.randf_range(0.8, 1.5)
			var basis := Basis(Vector3.UP, rng.randf() * TAU).scaled(Vector3.ONE * sc)
			reeds.append(Transform3D(basis, Vector3(q.x, water_y - 0.25, q.y)))
	elif roll < 0.48:
		# Pedras no canal e na margem (quebram o espelho e fazem corredeira).
		for _rock in rng.randi_range(1, 3):
			var q := p + side * rng.randf_range(-0.95, 0.95) * half \
					+ tangent * rng.randf_range(-5.0, 5.0)
			var sc := rng.randf_range(0.35, 1.15)
			var basis := Basis(Vector3.UP, rng.randf() * TAU).scaled(
					Vector3(sc, sc * rng.randf_range(0.55, 0.9), sc))
			rocks.append(Transform3D(basis, Vector3(q.x, water_y - 0.35, q.y)))
	elif roll < 0.54:
		# Tronco caído atravessando ou encostado na margem.
		var q := p + side * rng.randf_range(-0.5, 0.5) * half
		var basis := Basis(Vector3.UP, atan2(tangent.x, tangent.y) + rng.randf_range(-0.7, 0.7)) \
				.scaled(Vector3.ONE * rng.randf_range(0.8, 1.3))
		logs.append(Transform3D(basis, Vector3(q.x, water_y - 0.12, q.y)))
	elif roll < 0.60 and half > 3.6:
		# Vitória-régia em trecho largo e calmo.
		for _pad in rng.randi_range(2, 6):
			var q := p + side * rng.randf_range(-0.7, 0.7) * half \
					+ tangent * rng.randf_range(-6.0, 6.0)
			var sc := rng.randf_range(0.5, 1.1)
			var basis := Basis(Vector3.UP, rng.randf() * TAU).scaled(Vector3(sc, 1.0, sc))
			lilies.append(Transform3D(basis, Vector3(q.x, water_y + 0.10, q.y)))
	elif roll < 0.66 and half > 3.2:
		# Banco de areia encostado numa margem.
		var sgn := 1.0 if rng.randf() < 0.5 else -1.0
		var q := p + side * sgn * half * 0.78
		var basis := Basis(Vector3.UP, atan2(tangent.x, tangent.y)) \
				.scaled(Vector3(half * 0.55, 1.0, rng.randf_range(3.0, 5.5)))
		bars.append(Transform3D(basis, Vector3(q.x, water_y - 0.18, q.y)))


func _reed_mesh() -> ArrayMesh:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	for k in 5:
		var ang := TAU * float(k) / 5.0
		var base := Vector3(cos(ang) * 0.22, 0.0, sin(ang) * 0.22)
		_cone(st, base, 0.055, 1.7, Color(0.22, 0.42, 0.20), 4)
	_cone(st, Vector3(0.1, 1.15, 0.05), 0.09, 0.55, Color(0.36, 0.24, 0.14), 5)
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	return mesh


func _log_mesh() -> ArrayMesh:
	# Tronco deitado ao longo do Z local, com galho curto.
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var color := Color(0.38, 0.28, 0.19)
	for i in 6:
		var a0 := TAU * float(i) / 6.0
		var a1 := TAU * float(i + 1) / 6.0
		var p0 := Vector3(cos(a0) * 0.24, 0.24 + sin(a0) * 0.24, -2.3)
		var p1 := Vector3(cos(a1) * 0.24, 0.24 + sin(a1) * 0.24, -2.3)
		_quad(st, p0, p1, p1 + Vector3(0, 0, 4.6), p0 + Vector3(0, 0, 4.6), color)
	_cone(st, Vector3(0.1, 0.35, 0.8), 0.07, 0.9, color, 4)
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	return mesh


func _lily_mesh() -> ArrayMesh:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	_cone(st, Vector3.ZERO, 0.55, 0.07, Color(0.20, 0.44, 0.24), 8)
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	return mesh


func _sand_bar_mesh() -> ArrayMesh:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	_cone(st, Vector3.ZERO, 1.0, 0.5, Color(0.74, 0.68, 0.50), 9)
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	return mesh


# ---------- Construção de malhas (caixas, prismas, cones) ----------

func _setup_materials() -> void:
	_mat_vertex = StandardMaterial3D.new()
	_mat_vertex.vertex_color_use_as_albedo = true
	_mat_vertex.roughness = 0.92
	_mat_lantern = StandardMaterial3D.new()
	_mat_lantern.resource_name = "LanternGlow"
	_mat_lantern.albedo_color = Color(0.95, 0.72, 0.38)
	_mat_lantern.emission_enabled = true
	_mat_lantern.emission = Color(1.0, 0.57, 0.24)
	_mat_lantern.emission_energy_multiplier = 2.2


func _quad(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, d: Vector3, color: Color) -> void:
	for p in [a, b, c, a, c, d]:
		st.set_color(color)
		st.add_vertex(p)


func _tri(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, color: Color) -> void:
	for p in [a, b, c]:
		st.set_color(color)
		st.add_vertex(p)


# Caixa alinhada aos eixos locais; a fachada do edifício é o lado +Z.
func _box(st: SurfaceTool, center: Vector3, size: Vector3, color: Color) -> void:
	var h := size * 0.5
	var x0 := center.x - h.x
	var x1 := center.x + h.x
	var y0 := center.y - h.y
	var y1 := center.y + h.y
	var z0 := center.z - h.z
	var z1 := center.z + h.z
	_quad(st, Vector3(x0, y0, z1), Vector3(x1, y0, z1), Vector3(x1, y1, z1), Vector3(x0, y1, z1), color)  # frente +Z
	_quad(st, Vector3(x1, y0, z0), Vector3(x0, y0, z0), Vector3(x0, y1, z0), Vector3(x1, y1, z0), color)  # trás
	_quad(st, Vector3(x1, y0, z1), Vector3(x1, y0, z0), Vector3(x1, y1, z0), Vector3(x1, y1, z1), color)  # direita
	_quad(st, Vector3(x0, y0, z0), Vector3(x0, y0, z1), Vector3(x0, y1, z1), Vector3(x0, y1, z0), color)  # esquerda
	_quad(st, Vector3(x0, y1, z1), Vector3(x1, y1, z1), Vector3(x1, y1, z0), Vector3(x0, y1, z0), color)  # topo
	_quad(st, Vector3(x0, y0, z0), Vector3(x1, y0, z0), Vector3(x1, y0, z1), Vector3(x0, y0, z1), color)  # base


# Telhado de duas águas com cumeeira no eixo X.
func _roof(st: SurfaceTool, center: Vector3, width: float, depth: float, height: float, color: Color) -> void:
	var x0 := center.x - width * 0.5
	var x1 := center.x + width * 0.5
	var z0 := center.z - depth * 0.5
	var z1 := center.z + depth * 0.5
	var y0 := center.y
	var y1 := center.y + height
	_quad(st, Vector3(x0, y0, z1), Vector3(x1, y0, z1), Vector3(x1, y1, center.z), Vector3(x0, y1, center.z), color)
	_quad(st, Vector3(x1, y0, z0), Vector3(x0, y0, z0), Vector3(x0, y1, center.z), Vector3(x1, y1, center.z), color)
	_tri(st, Vector3(x1, y0, z1), Vector3(x1, y0, z0), Vector3(x1, y1, center.z), color)
	_tri(st, Vector3(x0, y0, z0), Vector3(x0, y0, z1), Vector3(x0, y1, center.z), color)


func _cone(st: SurfaceTool, base_center: Vector3, radius: float, height: float, color: Color, segments: int = 7) -> void:
	var apex := base_center + Vector3(0.0, height, 0.0)
	for i in segments:
		var a0 := TAU * float(i) / float(segments)
		var a1 := TAU * float(i + 1) / float(segments)
		var p0 := base_center + Vector3(cos(a0) * radius, 0.0, sin(a0) * radius)
		var p1 := base_center + Vector3(cos(a1) * radius, 0.0, sin(a1) * radius)
		_tri(st, p0, p1, apex, color)


func _cylinder(st: SurfaceTool, base_center: Vector3, radius: float, height: float, color: Color, segments: int = 8) -> void:
	for i in segments:
		var a0 := TAU * float(i) / float(segments)
		var a1 := TAU * float(i + 1) / float(segments)
		var p0 := base_center + Vector3(cos(a0) * radius, 0.0, sin(a0) * radius)
		var p1 := base_center + Vector3(cos(a1) * radius, 0.0, sin(a1) * radius)
		_quad(st, p0, p1, p1 + Vector3(0, height, 0), p0 + Vector3(0, height, 0), color)
		_tri(st, base_center + Vector3(0, height, 0), p0 + Vector3(0, height, 0), p1 + Vector3(0, height, 0), color)


# ---------- Edifícios ----------

const WALL_COLORS := [
	Color(0.74, 0.62, 0.46), Color(0.68, 0.54, 0.40), Color(0.78, 0.70, 0.56),
	Color(0.62, 0.48, 0.36), Color(0.70, 0.60, 0.50),
]
const ROOF_COLORS := [
	Color(0.45, 0.24, 0.16), Color(0.38, 0.20, 0.14), Color(0.30, 0.26, 0.28),
	Color(0.52, 0.34, 0.20), Color(0.24, 0.30, 0.26),
]


func _building_mesh(kind: String, rng: RandomNumberGenerator) -> ArrayMesh:
	var w := rng.randf_range(6.0, 8.5)
	var d := rng.randf_range(6.0, 8.0)
	var wall_h := rng.randf_range(3.2, 4.2)
	match kind:
		"town_hall", "temple", "library":
			w = rng.randf_range(11.0, 14.0); d = rng.randf_range(9.0, 12.0); wall_h = rng.randf_range(5.5, 7.0)
		"inn":
			w = rng.randf_range(10.0, 12.5); d = rng.randf_range(8.0, 10.0); wall_h = rng.randf_range(5.0, 6.5)
		"shop", "workshop", "infirmary":
			w = rng.randf_range(7.5, 10.0); d = rng.randf_range(7.0, 9.0); wall_h = rng.randf_range(3.8, 5.0)
		"stable", "barn", "depot", "mill":
			w = rng.randf_range(9.0, 12.0); d = rng.randf_range(7.0, 9.0); wall_h = rng.randf_range(3.6, 4.6)
		"guard_post", "lookout":
			w = rng.randf_range(4.5, 5.5); d = w; wall_h = rng.randf_range(6.5, 8.5)
		"shelter", "ruin":
			w = rng.randf_range(4.5, 6.5); d = rng.randf_range(4.5, 6.0); wall_h = rng.randf_range(2.4, 3.2)
		"well":
			w = 2.6; d = 2.6; wall_h = 1.1
	var wall: Color = WALL_COLORS[rng.randi_range(0, WALL_COLORS.size() - 1)]
	var roof_c: Color = ROOF_COLORS[rng.randi_range(0, ROOF_COLORS.size() - 1)]
	if kind in ["temple", "library", "town_hall"]:
		wall = Color(0.80, 0.76, 0.68)
	if kind == "ruin":
		wall = Color(0.55, 0.53, 0.50)
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	# Fundação de pedra um pouco enterrada: evita flutuar em terreno inclinado.
	_box(st, Vector3(0, -0.7, 0), Vector3(w + 0.7, 1.6, d + 0.7), Color(0.48, 0.46, 0.44))
	_box(st, Vector3(0, wall_h * 0.5, 0), Vector3(w, wall_h, d), wall)
	if kind == "well":
		_box(st, Vector3(-1.1, 1.5, 0), Vector3(0.28, 2.0, 0.28), Color(0.40, 0.30, 0.20))
		_box(st, Vector3(1.1, 1.5, 0), Vector3(0.28, 2.0, 0.28), Color(0.40, 0.30, 0.20))
		_roof(st, Vector3(0, 2.5, 0), 3.4, 3.4, 1.1, roof_c)
	elif kind == "ruin":
		# Sem telhado, paredes quebradas: blocos caídos ao lado.
		_box(st, Vector3(w * 0.7, 0.4, d * 0.4), Vector3(1.4, 0.8, 1.1), wall)
		_box(st, Vector3(-w * 0.65, 0.3, -d * 0.3), Vector3(1.0, 0.6, 1.3), wall)
	elif kind in ["guard_post", "lookout"]:
		_box(st, Vector3(0, wall_h + 0.35, 0), Vector3(w + 1.4, 0.7, d + 1.4), Color(0.42, 0.32, 0.22))
		_cone(st, Vector3(0, wall_h + 0.7, 0), w * 0.85, 2.6, roof_c, 4)
	elif kind == "mill":
		_roof(st, Vector3(0, wall_h, 0), w + 1.0, d + 1.0, 2.6, roof_c)
		# Pás do moinho na fachada.
		var hub := Vector3(0, wall_h + 1.2, d * 0.5 + 0.9)
		_box(st, hub, Vector3(0.5, 7.5, 0.22), Color(0.62, 0.54, 0.42))
		_box(st, hub, Vector3(7.5, 0.5, 0.22), Color(0.62, 0.54, 0.42))
	else:
		_roof(st, Vector3(0, wall_h, 0), w + 1.1, d + 1.1, rng.randf_range(2.2, 3.4), roof_c)
		if kind in ["house", "inn", "shop"]:
			_box(st, Vector3(w * 0.30, wall_h + 1.6, 0), Vector3(0.8, 2.4, 0.8), Color(0.52, 0.44, 0.40))
	# Porta na fachada (+Z).
	if kind != "well":
		_box(st, Vector3(0, 1.15, d * 0.5 + 0.06), Vector3(1.15, 2.3, 0.14), Color(0.30, 0.20, 0.13))
		_box(st, Vector3(0, 2.45, d * 0.5 + 0.18), Vector3(1.7, 0.18, 0.55), Color(0.40, 0.30, 0.20))
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	# Segunda superfície: janelas e lanterna da porta (material LanternGlow,
	# que o overworld.gd acende à noite).
	if kind not in ["well", "ruin", "stable", "barn", "depot"]:
		var glow := SurfaceTool.new()
		glow.begin(Mesh.PRIMITIVE_TRIANGLES)
		var win_y := minf(wall_h - 0.9, 2.1)
		for sx in [-1.0, 1.0]:
			_box(glow, Vector3(sx * w * 0.30, win_y, d * 0.5 + 0.05), Vector3(0.85, 1.0, 0.10), Color(1, 1, 1))
			_box(glow, Vector3(sx * (w * 0.5 + 0.05), win_y, 0), Vector3(0.10, 1.0, 0.85), Color(1, 1, 1))
		if wall_h > 4.6:
			for sx in [-1.0, 1.0]:
				_box(glow, Vector3(sx * w * 0.30, wall_h - 1.1, d * 0.5 + 0.05), Vector3(0.8, 0.95, 0.10), Color(1, 1, 1))
		_box(glow, Vector3(0.95, 2.15, d * 0.5 + 0.28), Vector3(0.30, 0.42, 0.30), Color(1, 1, 1))
		glow.generate_normals()
		mesh = glow.commit(mesh)
		mesh.surface_set_material(1, _mat_lantern)
	return mesh


func _settlement_composition(index: int, rng: RandomNumberGenerator) -> Array[String]:
	# Toda cidade tem o essencial para a simulação social funcionar:
	# estalagem (taverna), loja, oficina, estábulo, depósito, guarda e casas.
	var kinds: Array[String] = ["inn", "shop", "workshop", "stable", "depot", "guard_post"]
	if index == 0:
		kinds.append_array(["town_hall", "temple", "library", "infirmary", "inn", "shop"])
	else:
		if rng.randf() < 0.45:
			kinds.append("temple")
		if rng.randf() < 0.35:
			kinds.append("infirmary")
		if rng.randf() < 0.30:
			kinds.append("library")
		if rng.randf() < 0.40:
			kinds.append("mill")
		if rng.randf() < 0.55:
			kinds.append("barn")
		if rng.randf() < 0.30:
			kinds.append("inn")
		if rng.randf() < 0.45:
			kinds.append("shop")
		if rng.randf() < 0.40:
			kinds.append("workshop")
		if rng.randf() < 0.50:
			kinds.append("stable")
	kinds.append("well")
	kinds.append("lookout")
	var houses := rng.randi_range(13, 19) if index > 0 else 22
	for _i in houses:
		kinds.append("house")
	if rng.randf() < 0.35:
		kinds.append("ruin")
	if rng.randf() < 0.40:
		kinds.append("shelter")
	return kinds


func _build_settlement(index: int) -> void:
	var center := settlement_positions[index]
	var rng := RandomNumberGenerator.new()
	rng.seed = world_seed + 1000 + index * 77
	var kinds := _settlement_composition(index, rng)
	# Praça central.
	var plaza := MeshInstance3D.new()
	plaza.name = "proc_settlement_%02d_plaza" % (index + 1)
	var pst := SurfaceTool.new()
	pst.begin(Mesh.PRIMITIVE_TRIANGLES)
	_cylinder(pst, Vector3.ZERO, 15.0, 0.22, Color(0.47, 0.42, 0.34), 18)
	pst.generate_normals()
	var plaza_mesh := pst.commit()
	plaza_mesh.surface_set_material(0, _mat_vertex)
	plaza.mesh = plaza_mesh
	plaza.position = Vector3(center.x, center.y + 0.05, center.z)
	plaza.set_meta("skip_collision", true)
	add_child(plaza)
	# Edifícios em anéis ao redor da praça, fachada voltada para o centro.
	var placed: Array[Vector2] = []
	var number := 0
	for kind in kinds:
		number += 1
		var pos := Vector2.ZERO
		var found := false
		for _try in 60:
			var angle := rng.randf() * TAU
			var radius := rng.randf_range(21.0, 72.0)
			if kind in ["town_hall", "temple", "library", "inn"]:
				radius = rng.randf_range(20.0, 34.0)
			if kind in ["stable", "barn", "mill", "lookout", "ruin"]:
				radius = rng.randf_range(48.0, 80.0)
			var candidate := Vector2(center.x, center.z) + Vector2(cos(angle), sin(angle)) * radius
			var ok := true
			for other in placed:
				if other.distance_to(candidate) < 13.5:
					ok = false
					break
			if ok:
				pos = candidate
				found = true
				break
		if not found:
			continue
		placed.append(pos)
		var mi := MeshInstance3D.new()
		mi.name = "proc_settlement_%02d_building_%03d_%s" % [index + 1, number, kind]
		mi.mesh = _building_mesh(kind, rng)
		var ground_y := height_at(pos.x, pos.y)
		mi.position = Vector3(pos.x, ground_y - 0.15, pos.y)
		# Fachada (+Z local) apontando para a praça.
		var to_center := Vector2(center.x - pos.x, center.z - pos.y)
		mi.rotation.y = atan2(to_center.x, to_center.y) + rng.randf_range(-0.12, 0.12)
		add_child(mi)
		building_count += 1
	# Caminhos de terra da praça até a porta de cada edifício.
	var path_st := SurfaceTool.new()
	path_st.begin(Mesh.PRIMITIVE_TRIANGLES)
	for pos in placed:
		var from := Vector3(center.x, center.y + 0.30, center.z)
		var to := Vector3(pos.x, height_at(pos.x, pos.y) + 0.30, pos.y)
		var dir := (to - from)
		dir.y = 0.0
		if dir.length_squared() < 1.0:
			continue
		var side := Vector3(-dir.z, 0.0, dir.x).normalized() * 1.15
		_quad(path_st, from - side, to - side, to + side, from + side, Color(0.52, 0.43, 0.31))
	path_st.generate_normals()
	var path_mesh := path_st.commit()
	if path_mesh != null and path_mesh.get_surface_count() > 0:
		path_mesh.surface_set_material(0, _mat_vertex)
		var paths := MeshInstance3D.new()
		paths.name = "proc_settlement_%02d_paths" % (index + 1)
		paths.mesh = path_mesh
		paths.set_meta("skip_collision", true)
		add_child(paths)


# ---------- POIs e casa da bruxa ----------

func _poi_mesh(kind: String, rng: RandomNumberGenerator) -> ArrayMesh:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var stone := Color(0.52, 0.50, 0.48)
	var wood := Color(0.42, 0.32, 0.22)
	match kind:
		"camp":
			for i in 3:
				var a := TAU * float(i) / 3.0 + rng.randf_range(-0.3, 0.3)
				var p := Vector3(cos(a) * 5.5, 0, sin(a) * 5.5)
				_cone(st, p, 2.6, 2.8, Color(0.55, 0.46, 0.34), 6)
			_cylinder(st, Vector3.ZERO, 1.1, 0.35, Color(0.25, 0.22, 0.20), 8)
			_cone(st, Vector3(0, 0.3, 0), 0.55, 1.1, Color(0.95, 0.55, 0.18), 6)
		"ruins":
			for i in 6:
				var a := TAU * float(i) / 6.0
				var p := Vector3(cos(a) * 6.0, 0, sin(a) * 6.0)
				_cylinder(st, p, 0.65, rng.randf_range(1.6, 4.6), stone, 7)
			_box(st, Vector3(0, 0.35, 0), Vector3(7.0, 0.7, 7.0), stone)
			_box(st, Vector3(2.5, 0.5, -2.0), Vector3(2.2, 1.0, 1.2), stone)
		"shrine":
			for i in 7:
				var a := TAU * float(i) / 7.0
				var p := Vector3(cos(a) * 4.6, 0, sin(a) * 4.6)
				_box(st, p + Vector3(0, rng.randf_range(0.9, 1.5), 0), Vector3(1.1, rng.randf_range(1.8, 3.0), 0.8), stone)
			_box(st, Vector3(0, 0.65, 0), Vector3(2.4, 1.3, 1.4), Color(0.62, 0.60, 0.56))
		"cave", "dungeon":
			# Maciço rochoso com boca escura; a entrada jogável da cripta é
			# construída pelo overworld.gd no marcador do POI.
			_cone(st, Vector3(0, 0, -2.5), 8.5, 9.0, Color(0.44, 0.42, 0.42), 8)
			_box(st, Vector3(0, 1.9, 3.4), Vector3(3.4, 3.8, 1.2), Color(0.08, 0.08, 0.10))
			_box(st, Vector3(-2.6, 2.2, 3.2), Vector3(1.2, 4.4, 1.4), stone)
			_box(st, Vector3(2.6, 2.2, 3.2), Vector3(1.2, 4.4, 1.4), stone)
			_box(st, Vector3(0, 4.6, 3.2), Vector3(6.4, 1.1, 1.4), stone)
		"watchtower":
			_cylinder(st, Vector3.ZERO, 3.0, 11.0, stone, 9)
			_cylinder(st, Vector3(0, 11.0, 0), 3.9, 1.0, wood, 9)
			_cone(st, Vector3(0, 12.0, 0), 4.2, 3.2, Color(0.38, 0.22, 0.15), 9)
			_box(st, Vector3(0, 1.2, 2.95), Vector3(1.2, 2.4, 0.2), Color(0.25, 0.18, 0.12))
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	return mesh


func _build_poi(index: int) -> void:
	var pos := poi_positions[index]
	var kind: String = POI_KINDS[index]
	var rng := RandomNumberGenerator.new()
	rng.seed = world_seed + 5000 + index * 131
	var mi := MeshInstance3D.new()
	mi.name = "OW_Landmark_%03d_%s" % [index + 1, kind]
	mi.mesh = _poi_mesh(kind, rng)
	mi.position = Vector3(pos.x, height_at(pos.x, pos.z) - 0.2, pos.z)
	mi.rotation.y = rng.randf() * TAU
	add_child(mi)


var _witch_pos := Vector2(-900.0, 500.0)


func _place_witch_hut() -> void:
	# Cabana isolada em área de mata, longe das cidades.
	var best := Vector2(-900.0, 500.0)
	var best_score := -1e9
	for _try in 300:
		var p := Vector2(_rng.randf_range(-1500.0, 1500.0), _rng.randf_range(-1500.0, 1500.0))
		var h := raw_height(p.x, p.y)
		if h < 5.0 or h > 40.0:
			continue
		var min_city := 1e9
		for s in settlement_positions:
			min_city = minf(min_city, Vector2(s.x, s.z).distance_to(p))
		if min_city < 260.0:
			continue
		var score := _noise_moisture.get_noise_2d(p.x, p.y) * 10.0 + minf(min_city, 700.0) * 0.01
		if score > best_score:
			best_score = score
			best = p
	_witch_pos = best
	_flat_discs.append({"pos": best, "radius": 46.0, "height": clampf(raw_height(best.x, best.y), 5.0, 38.0)})


func _build_witch_hut() -> void:
	var best := _witch_pos
	var rng := RandomNumberGenerator.new()
	rng.seed = world_seed + 999
	var mi := MeshInstance3D.new()
	mi.name = "OW_WitchHut"
	mi.mesh = _building_mesh("house", rng)
	mi.position = Vector3(best.x, height_at(best.x, best.y) - 0.15, best.y)
	mi.rotation.y = rng.randf() * TAU
	add_child(mi)


# ---------- Vegetação e rochas (MultiMesh) ----------

func _tree_mesh() -> ArrayMesh:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	_cylinder(st, Vector3.ZERO, 0.32, 2.6, Color(0.36, 0.26, 0.18), 6)
	_cone(st, Vector3(0, 2.2, 0), 2.3, 4.6, Color(0.16, 0.36, 0.18), 7)
	_cone(st, Vector3(0, 4.4, 0), 1.6, 3.6, Color(0.20, 0.42, 0.20), 7)
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	return mesh


func _rock_mesh() -> ArrayMesh:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	_box(st, Vector3(0, 0.55, 0), Vector3(1.9, 1.3, 1.5), Color(0.50, 0.49, 0.47))
	_box(st, Vector3(0.7, 1.05, 0.2), Vector3(1.1, 0.9, 1.0), Color(0.56, 0.55, 0.52))
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	return mesh


func _bush_mesh() -> ArrayMesh:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	_cone(st, Vector3(0, 0.1, 0), 1.05, 1.25, Color(0.18, 0.38, 0.19), 7)
	_cone(st, Vector3(0.55, 0.05, 0.3), 0.7, 0.9, Color(0.22, 0.44, 0.21), 6)
	st.generate_normals()
	var mesh := st.commit()
	mesh.surface_set_material(0, _mat_vertex)
	return mesh


func _scatter_vegetation() -> void:
	var tree_transforms: Array[Transform3D] = []
	var bush_transforms: Array[Transform3D] = []
	var rock_transforms: Array[Transform3D] = []
	# Floresta densa: umidade alta fecha a mata (probabilidade ao quadrado
	# concentra), cada árvore aceita pode ganhar satélites e arbustos ao redor.
	for _try in 90000:
		if tree_transforms.size() >= 9500 and rock_transforms.size() >= 900:
			break
		var p := Vector2(_rng.randf_range(-1720.0, 1720.0), _rng.randf_range(-1720.0, 1720.0))
		var h := height_at(p.x, p.y)
		if h < 1.6 or h > 62.0:
			continue
		var rinfo := _river_info(p.x, p.y)
		if rinfo.x < rinfo.y + 2.5:
			continue  # dentro do canal não nasce árvore (juncos cuidam da margem)
		var near_city := false
		for s in settlement_positions:
			if Vector2(s.x, s.z).distance_to(p) < 92.0:
				near_city = true
				break
		if near_city:
			continue
		var moisture := _noise_moisture.get_noise_2d(p.x, p.y) * 0.5 + 0.5
		var slope := _slope_at(p.x, p.y)
		if slope < 0.5 and _rng.randf() < moisture * moisture * 1.15 and tree_transforms.size() < 9500:
			var scale := _rng.randf_range(0.8, 1.7)
			var basis := Basis(Vector3.UP, _rng.randf() * TAU).scaled(Vector3.ONE * scale)
			tree_transforms.append(Transform3D(basis, Vector3(p.x, h - 0.15, p.y)))
			# Satélites: família de árvores fecha os vãos da mata.
			if moisture > 0.55 and _rng.randf() < 0.6:
				for _sat in _rng.randi_range(1, 2):
					if tree_transforms.size() >= 9500:
						break
					var sp := p + Vector2(_rng.randf_range(-6.5, 6.5), _rng.randf_range(-6.5, 6.5))
					var sh := height_at(sp.x, sp.y)
					if sh < 1.6 or sh > 62.0:
						continue
					var ss := _rng.randf_range(0.55, 1.25)
					var sb := Basis(Vector3.UP, _rng.randf() * TAU).scaled(Vector3.ONE * ss)
					tree_transforms.append(Transform3D(sb, Vector3(sp.x, sh - 0.15, sp.y)))
			# Sub-bosque.
			if _rng.randf() < 0.5 and bush_transforms.size() < 5200:
				var bp := p + Vector2(_rng.randf_range(-3.6, 3.6), _rng.randf_range(-3.6, 3.6))
				var bh := height_at(bp.x, bp.y)
				if bh >= 1.6:
					var bs := _rng.randf_range(0.7, 1.6)
					var bb := Basis(Vector3.UP, _rng.randf() * TAU).scaled(Vector3.ONE * bs)
					bush_transforms.append(Transform3D(bb, Vector3(bp.x, bh - 0.1, bp.y)))
		elif rock_transforms.size() < 900 and _rng.randf() < 0.10:
			var scale := _rng.randf_range(0.7, 2.6)
			var basis := Basis(Vector3.UP, _rng.randf() * TAU).scaled(Vector3(scale, scale * _rng.randf_range(0.6, 1.1), scale))
			rock_transforms.append(Transform3D(basis, Vector3(p.x, h - 0.25, p.y)))
	_add_multimesh("OW_Trees", _tree_mesh(), tree_transforms)
	_add_multimesh("OW_Bushes", _bush_mesh(), bush_transforms)
	_add_multimesh("OW_Rocks", _rock_mesh(), rock_transforms)


func _add_multimesh(node_name: String, mesh: ArrayMesh, transforms: Array[Transform3D]) -> void:
	if transforms.is_empty():
		return
	var mm := MultiMesh.new()
	mm.transform_format = MultiMesh.TRANSFORM_3D
	mm.mesh = mesh
	mm.instance_count = transforms.size()
	for i in transforms.size():
		mm.set_instance_transform(i, transforms[i])
	var mmi := MultiMeshInstance3D.new()
	mmi.name = node_name
	mmi.multimesh = mm
	mmi.custom_aabb = AABB(Vector3(-WORLD_HALF, -30, -WORLD_HALF), Vector3(WORLD_HALF * 2, 220, WORLD_HALF * 2))
	add_child(mmi)


# ---------- Marcadores ----------

func _marker(node_name: String, pos: Vector3) -> void:
	var m := Node3D.new()
	m.name = node_name
	m.position = pos
	add_child(m)


func _place_markers() -> void:
	for i in settlement_positions.size():
		var s := settlement_positions[i]
		_marker("settlement_%02d" % (i + 1), Vector3(s.x, height_at(s.x, s.z), s.z))
	for i in poi_positions.size():
		var p := poi_positions[i]
		_marker("poi_%03d_%s" % [i + 1, POI_KINDS[i]], Vector3(p.x, height_at(p.x, p.z), p.z))
	var home := settlement_positions[0]
	_marker("inicio_jogador", Vector3(home.x, height_at(home.x, home.z), home.z + 10.0))
	# Spawns de campo com os tipos que o overworld já conhece.
	var spawn_kinds := ["rato", "lobo", "esqueleto", "orc", "aranha", "bandido"]
	var placed := 0
	for _try in 400:
		if placed >= 42:
			break
		var p := Vector2(_rng.randf_range(-1600.0, 1600.0), _rng.randf_range(-1600.0, 1600.0))
		var h := height_at(p.x, p.y)
		if h < 2.5 or h > 70.0:
			continue
		var too_close := false
		for s in settlement_positions:
			if Vector2(s.x, s.z).distance_to(p) < 150.0:
				too_close = true
				break
		if too_close:
			continue
		placed += 1
		_marker("spawn_%s_%d" % [spawn_kinds[placed % spawn_kinds.size()], placed],
			Vector3(p.x, h, p.y))


# Máscara de vegetação para o environment_details.gd: verde onde há terra
# baixa e úmida. u/v mapeiam [-WORLD_HALF, WORLD_HALF] em x/z.
func get_green_mask_image() -> Image:
	var size := 256
	var image := Image.create(size, size, false, Image.FORMAT_RGBA8)
	for py in size:
		var z := -WORLD_HALF + (float(py) + 0.5) / float(size) * WORLD_HALF * 2.0
		for px in size:
			var x := -WORLD_HALF + (float(px) + 0.5) / float(size) * WORLD_HALF * 2.0
			var h := raw_height(x, z)
			var moisture := _noise_moisture.get_noise_2d(x, z) * 0.5 + 0.5
			var green := 0.0
			if h > 1.4 and h < 42.0:
				green = clampf(0.35 + moisture * 0.65, 0.0, 1.0)
			image.set_pixel(px, py, Color(0.1, green, 0.1, 1.0))
	return image
