shader_type spatial;
render_mode cull_disabled, depth_prepass_alpha, diffuse_burley, specular_schlick_ggx;

// Água de rio do mundo procedural. UV.x atravessa o rio (0..1, margem a
// margem), UV.y cresce rio abaixo em unidades de ~12 m. A cor escurece no
// meio (mais fundo), clareia nas margens com espuma, e faixas de correnteza
// descem com o tempo — sem virar uma fita azul chapada.
uniform vec4 deep_color : source_color = vec4(0.012, 0.10, 0.14, 0.88);
uniform vec4 shallow_color : source_color = vec4(0.16, 0.38, 0.36, 0.62);
uniform vec4 foam_color : source_color = vec4(0.85, 0.92, 0.92, 0.85);
uniform float flow_speed : hint_range(0.0, 3.0, 0.01) = 1.15;
uniform float ripple_strength : hint_range(0.0, 0.2, 0.005) = 0.06;

float hash21(vec2 p) {
	p = fract(p * vec2(234.34, 435.345));
	p += dot(p, p + 34.23);
	return fract(p.x * p.y);
}

float vnoise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	float a = hash21(i);
	float b = hash21(i + vec2(1.0, 0.0));
	float c = hash21(i + vec2(0.0, 1.0));
	float d = hash21(i + vec2(1.0, 1.0));
	return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

float flow_field(vec2 uv, float t) {
	// Faixas alongadas rio abaixo: variação rápida atravessando, lenta ao longo.
	float along = uv.y - t * flow_speed * 0.09;
	float lanes = vnoise(vec2(uv.x * 9.0, along * 1.6));
	float streaks = vnoise(vec2(uv.x * 26.0, along * 3.2));
	float chop = vnoise(vec2(uv.x * 14.0 + along * 2.0, along * 9.0));
	return lanes * 0.55 + streaks * 0.30 + chop * 0.15;
}

void fragment() {
	float across = abs(UV.x * 2.0 - 1.0); // 0 no meio, 1 na margem
	float flow = flow_field(UV, TIME);
	float flow2 = flow_field(UV * vec2(1.7, 0.6) + 3.1, TIME * 1.23);

	// Normal perturbada pela correnteza (derivadas do campo de fluxo).
	float e = 0.012;
	float dhx = flow_field(UV + vec2(e, 0.0), TIME) - flow_field(UV - vec2(e, 0.0), TIME);
	float dhy = flow_field(UV + vec2(0.0, e), TIME) - flow_field(UV - vec2(0.0, e), TIME);
	vec2 uv_dx = dFdx(UV);
	vec2 uv_dy = dFdy(UV);
	float det = uv_dx.x * uv_dy.y - uv_dx.y * uv_dy.x;
	if (abs(det) > 0.00001) {
		vec3 p_dx = dFdx(VERTEX);
		vec3 p_dy = dFdy(VERTEX);
		vec3 tangent = normalize((p_dx * uv_dy.y - p_dy * uv_dx.y) / det);
		vec3 bitangent = normalize((p_dy * uv_dx.x - p_dx * uv_dy.x) / det);
		NORMAL = normalize(NORMAL - tangent * dhx * ripple_strength
				- bitangent * dhy * ripple_strength);
	}

	vec4 base = mix(deep_color, shallow_color, smoothstep(0.25, 1.0, across));
	base.rgb *= 0.88 + flow * 0.30 + flow2 * 0.10;

	// Espuma nas margens e em trechos de correnteza forte.
	float edge_foam = smoothstep(0.86, 0.995, across + (flow - 0.5) * 0.10);
	float rapids_foam = smoothstep(0.78, 0.95, flow2) * smoothstep(0.9, 0.3, across) * 0.35;
	float foam = clamp(edge_foam * 0.8 + rapids_foam, 0.0, 1.0);
	base.rgb = mix(base.rgb, foam_color.rgb, foam);
	base.a = mix(base.a, foam_color.a, foam);

	ALBEDO = base.rgb;
	ALPHA = base.a;
	ROUGHNESS = mix(0.12, 0.55, foam);
	SPECULAR = 0.65;
	METALLIC = 0.0;
}
