extends StaticBody3D

# Nó coletável do mundo aberto (minério ou erva), criado por
# overworld.gd::_add_resource_site() e configurado via configure().
# O jogador mira no nó e interage: overworld.harvest_resource() chama
# gather(), que devolve o rendimento e esconde o nó até o respawn.

var resource_id: String = ""
var site_id: String = ""
var site_name: String = ""
var yield_amount: int = 1
var ordinal: int = 1
var respawn_seconds: float = 80.0

var _available: bool = true
var _visual_root: Node3D = null
var _collision_shape: CollisionShape3D = null
var _respawn_timer: Timer = null

const ORE_ACCENTS := {
	"iron_ore": Color(0.32, 0.30, 0.34),
	"copper_ore": Color(0.72, 0.38, 0.20),
	"silver_ore": Color(0.82, 0.86, 0.92),
}

const HERB_ACCENTS := {
	"healing_herb": Color(0.85, 0.30, 0.28),
	"bitterleaf": Color(0.55, 0.35, 0.75),
	"silverleaf": Color(0.85, 0.90, 0.95),
}


func configure(data: Dictionary) -> void:
	resource_id = str(data.get("resource_id", ""))
	site_id = str(data.get("site_id", ""))
	site_name = str(data.get("site_name", ""))
	yield_amount = maxi(1, int(data.get("yield", 1)))
	ordinal = maxi(1, int(data.get("ordinal", 1)))
	respawn_seconds = maxf(1.0, float(data.get("respawn_seconds", 80.0)))
	name = "WorldResource_%s_%d" % [resource_id, ordinal]
	_build()


func can_gather() -> bool:
	return _available and resource_id != ""


func gather() -> Dictionary:
	if not can_gather():
		return {}
	_available = false
	_set_present(false)
	if _respawn_timer != null:
		_respawn_timer.start(respawn_seconds)
	return {
		"resource_id": resource_id,
		"amount": yield_amount,
		"site_id": site_id,
		"site_name": site_name,
	}


func _on_respawn_timeout() -> void:
	_available = true
	_set_present(true)


func _set_present(present: bool) -> void:
	visible = present
	if _collision_shape != null:
		_collision_shape.disabled = not present


func _build() -> void:
	# Camada 2 é a camada de interação (mesma da hitbox dos cavalos):
	# permite mirar/coletar sem bloquear a locomoção do jogador.
	collision_layer = 2
	collision_mask = 0

	_collision_shape = CollisionShape3D.new()
	var sphere := SphereShape3D.new()
	sphere.radius = 0.5
	_collision_shape.shape = sphere
	_collision_shape.position = Vector3(0.0, 0.4, 0.0)
	add_child(_collision_shape)

	_respawn_timer = Timer.new()
	_respawn_timer.one_shot = true
	_respawn_timer.timeout.connect(_on_respawn_timeout)
	add_child(_respawn_timer)

	_visual_root = Node3D.new()
	_visual_root.name = "Visual"
	# Variação determinística por ordinal, para os nós do mesmo local
	# não parecerem cópias idênticas.
	_visual_root.rotation.y = float(ordinal) * 1.37
	var scale_factor := 0.9 + 0.08 * float(ordinal % 3)
	_visual_root.scale = Vector3.ONE * scale_factor
	add_child(_visual_root)

	if ORE_ACCENTS.has(resource_id):
		_build_ore()
	else:
		_build_herb()


func _material(color: Color) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.roughness = 0.95
	return material


func _add_mesh(mesh: PrimitiveMesh, local_position: Vector3, local_scale: Vector3, color: Color, local_rotation: Vector3 = Vector3.ZERO) -> MeshInstance3D:
	var instance := MeshInstance3D.new()
	instance.mesh = mesh
	instance.position = local_position
	instance.scale = local_scale
	instance.rotation = local_rotation
	instance.material_override = _material(color)
	instance.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_visual_root.add_child(instance)
	return instance


func _build_ore() -> void:
	var rock_color := Color(0.42, 0.40, 0.42)
	var accent: Color = ORE_ACCENTS.get(resource_id, Color(0.6, 0.6, 0.6))
	# Afloramento de rochas com veios/cristais do minério à mostra.
	_add_mesh(SphereMesh.new(), Vector3(0.0, 0.28, 0.0), Vector3(0.95, 0.62, 0.85), rock_color)
	_add_mesh(SphereMesh.new(), Vector3(0.38, 0.18, 0.22), Vector3(0.55, 0.4, 0.5), rock_color.darkened(0.15))
	_add_mesh(SphereMesh.new(), Vector3(-0.36, 0.15, -0.18), Vector3(0.48, 0.34, 0.44), rock_color.lightened(0.08))
	for i in range(4):
		var angle := float(i) * TAU / 4.0 + float(ordinal) * 0.4
		var offset := Vector3(cos(angle) * 0.3, 0.48 + 0.07 * float(i % 2), sin(angle) * 0.26)
		_add_mesh(
			PrismMesh.new(),
			offset,
			Vector3(0.16, 0.34, 0.16),
			accent,
			Vector3(sin(angle) * 0.5, angle, cos(angle) * 0.5)
		)


func _build_herb() -> void:
	var leaf_color := Color(0.24, 0.48, 0.22)
	var accent: Color = HERB_ACCENTS.get(resource_id, Color(0.9, 0.85, 0.4))
	# Moita de folhas com flores/frutos coloridos indicando a espécie.
	_add_mesh(SphereMesh.new(), Vector3(0.0, 0.22, 0.0), Vector3(0.8, 0.5, 0.8), leaf_color)
	_add_mesh(SphereMesh.new(), Vector3(0.3, 0.16, 0.18), Vector3(0.5, 0.36, 0.5), leaf_color.lightened(0.12))
	_add_mesh(SphereMesh.new(), Vector3(-0.3, 0.16, -0.14), Vector3(0.46, 0.34, 0.46), leaf_color.darkened(0.12))
	for i in range(6):
		var angle := float(i) * TAU / 6.0 + float(ordinal) * 0.3
		var offset := Vector3(cos(angle) * 0.3, 0.42 + 0.06 * float(i % 3), sin(angle) * 0.3)
		_add_mesh(SphereMesh.new(), offset, Vector3(0.13, 0.13, 0.13), accent)
