# Daggerfall Overworld Generator — v0.13.3
# Novidades em relação à v0.12.0 (pacote de desempenho/visual):
#   * Atlas único das construções: 2 primitivas por casa (atlas + lanterna).
#   * Janelas e lanternas como planos, não caixas completas.
#   * Vegetação em chunks 4x4 (culling no Godot) e copas/troncos simplificados.
#   * Ruas internas mais estreitas que as estradas + praça de pedra pintada.
#   * Exportação: JPEG, sem vertex colors, sem -colonly (opcional), com
#     validação do GLB gerado (tamanho, primitivas, metadados).
#   * Limpeza de imagens/materiais órfãos de gerações anteriores.
# v0.13.1: florestas densas de verdade (amostragem fina + agrupamento +
#   sub-bosque: arbustos, mudas, pedras e troncos caídos) e muralha com
#   origem no centro da cidade, mais grossa e com ameias.
bl_info = {
    "name": "Procedural RPG Overworld Generator",
    "author": "Ravenhold / Custom",
    "version": (0, 13, 3),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar (N) > Overworld",
    "description": "Gera um overworld contínuo de RPG com relevo, biomas, rios, estradas, assentamentos e POIs (Daggerfall Overworld Generator v0.13.0)",
    "category": "Add Mesh",
}

import heapq
import json
import math
import random
import os
import struct
import time
from datetime import datetime, timezone
from array import array

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty,
                       PointerProperty, StringProperty)
from bpy_extras.io_utils import ExportHelper
from mathutils import Vector, noise


ROOT_COLLECTION = "Overworld_Generated"
SEA_FLOOR_DEPTH = 32.0
GENERATOR_NAME = "Procedural RPG Overworld Generator"
GENERATOR_VERSION = "0.13.3"
METADATA_SCHEMA_VERSION = 4
ROAD_MASK_ATTR = "OW_RoadMask"
ROAD_COLOR = (0.30, 0.23, 0.15, 1)
PREVIOUS_SUFFIX = "__ow_prev"
SQRT2 = math.sqrt(2.0)
NEIGHBORS8 = [(-1, -1, SQRT2), (-1, 0, 1.0), (-1, 1, SQRT2), (0, -1, 1.0),
              (0, 1, 1.0), (1, -1, SQRT2), (1, 0, 1.0), (1, 1, SQRT2)]
GODOT_MARKER_HINT = ("Empty -> Node3D on glTF import. Export with 'Include > Custom Properties' "
                     "so these keys arrive as node extras/metadata.")

# Biomas possuem variantes de cor para quebrar a aparência de uma única cor chapada.
BIOME_VARIANTS = {
    "OceanFloor": [
        ("OW_OceanFloor_A", (0.11, 0.20, 0.22, 1)),
        ("OW_OceanFloor_B", (0.13, 0.22, 0.24, 1)),
        ("OW_OceanFloor_C", (0.10, 0.18, 0.21, 1)),
    ],
    "Beach": [
        ("OW_Beach_A", (0.72, 0.63, 0.43, 1)),
        ("OW_Beach_B", (0.78, 0.68, 0.47, 1)),
        ("OW_Beach_C", (0.68, 0.59, 0.40, 1)),
    ],
    "Grassland": [
        ("OW_Grassland_A", (0.27, 0.43, 0.20, 1)),
        ("OW_Grassland_B", (0.31, 0.46, 0.22, 1)),
        ("OW_Grassland_C", (0.23, 0.39, 0.18, 1)),
    ],
    "ForestFloor": [
        ("OW_ForestFloor_A", (0.15, 0.32, 0.16, 1)),
        ("OW_ForestFloor_B", (0.18, 0.35, 0.18, 1)),
        ("OW_ForestFloor_C", (0.12, 0.28, 0.14, 1)),
    ],
    "Desert": [
        ("OW_Desert_A", (0.70, 0.52, 0.30, 1)),
        ("OW_Desert_B", (0.76, 0.58, 0.34, 1)),
        ("OW_Desert_C", (0.65, 0.47, 0.27, 1)),
    ],
    "Rock": [
        ("OW_Rock_A", (0.39, 0.40, 0.39, 1)),
        ("OW_Rock_B", (0.46, 0.46, 0.43, 1)),
        ("OW_Rock_C", (0.34, 0.35, 0.35, 1)),
    ],
    "Snow": [
        ("OW_Snow_A", (0.83, 0.87, 0.88, 1)),
        ("OW_Snow_B", (0.92, 0.93, 0.91, 1)),
        ("OW_Snow_C", (0.75, 0.82, 0.84, 1)),
    ],
    "Marsh": [
        ("OW_Marsh_A", (0.30, 0.40, 0.27, 1)),
        ("OW_Marsh_B", (0.34, 0.44, 0.29, 1)),
        ("OW_Marsh_C", (0.26, 0.36, 0.25, 1)),
    ],
}

# Baked river channel colour (muted wet silt/gravel, no blue tint).
RIVERBED_COLOR = (0.27, 0.23, 0.17)

EXTRA_MATERIALS = {
    "OW_OceanWater": (0.055, 0.22, 0.32, 1),
    "OW_RiverWater": (0.004, 0.045, 0.070, 0.88),  # linear: verde-azul escuro translúcido
    "OW_RoadDirt": (0.30, 0.23, 0.15, 1),
    "OW_WallPlaster": (0.55, 0.46, 0.34, 1),
    "OW_RoofThatch": (0.31, 0.19, 0.11, 1),
    "OW_Wood": (0.24, 0.14, 0.075, 1),
    "OW_Stone": (0.38, 0.38, 0.35, 1),
    "OW_StoneLight": (0.48, 0.47, 0.42, 1),
    "OW_EntranceDark": (0.035, 0.045, 0.045, 1),
    "OW_Cloth": (0.42, 0.27, 0.15, 1),
    "OW_Leaves_A": (0.12, 0.31, 0.13, 1),
    "OW_Leaves_B": (0.18, 0.38, 0.16, 1),
    "OW_Leaves_C": (0.22, 0.34, 0.13, 1),
    "OW_Pine": (0.075, 0.25, 0.13, 1),
    "OW_Trunk": (0.22, 0.13, 0.065, 1),
    "OW_Riverbed": (0.09, 0.075, 0.05, 1),
    "OW_RiverBank": (0.045, 0.035, 0.02, 1),
    "OW_RiverBankGrass": (0.05, 0.10, 0.03, 1),
    "OW_RiverFoam": (0.55, 0.62, 0.62, 0.35),
}

# Real tileable image textures retained from v0.4.6. These maps are supported by glTF/GLB.
BUILDING_TEXTURE_COLORS = {
    "OW_WallPlaster": (0.66, 0.56, 0.41, 1.0),
    "OW_RoofThatch": (0.49, 0.36, 0.19, 1.0),
    "OW_Wood": (0.34, 0.22, 0.115, 1.0),
    "OW_Stone": (0.38, 0.38, 0.35, 1.0),
    "OW_StoneLight": (0.48, 0.47, 0.42, 1.0),
}

BUILDING_TEXTURE_SPECS = {
    "OW_WallPlaster": ("plaster", 7.0),
    "OW_RoofThatch": ("thatch", 4.8),
    "OW_Wood": ("wood", 3.0),
    "OW_Stone": ("stone", 4.8),
    "OW_StoneLight": ("stone_light", 4.8),
}


# Shared packed textures, independently combined per building (no external files).
for _name, _pattern, _color, _scale in (
    ("OW_PlasterIvory", "plaster", (0.78, 0.75, 0.65, 1), 5.0),
    ("OW_PlasterOchre", "plaster", (0.64, 0.48, 0.29, 1), 5.0),
    ("OW_PlasterRose", "plaster", (0.63, 0.43, 0.37, 1), 5.0),
    ("OW_TimberPlaster", "timber_plaster", (0.76, 0.71, 0.57, 1), 4.0),
    ("OW_RoofTile", "tile", (0.57, 0.23, 0.13, 1), 3.5),
    ("OW_RoofSlate", "slate", (0.34, 0.39, 0.42, 1), 3.5),
):
    EXTRA_MATERIALS[_name] = _color
    BUILDING_TEXTURE_COLORS[_name] = _color
    BUILDING_TEXTURE_SPECS[_name] = (_pattern, _scale)
EXTRA_MATERIALS["OW_WindowGlass"] = (0.14, 0.23, 0.24, 1)
# Lanternas de parede: material emissivo (glow noturno), exportado no GLB.
EXTRA_MATERIALS["OW_LanternGlow"] = (1.0, 0.62, 0.25, 1)
EXTRA_MATERIALS["OW_Tilled"] = (0.29, 0.21, 0.13, 1)
EXTRA_MATERIALS["OW_Crop"] = (0.55, 0.52, 0.24, 1)
EXTRA_MATERIALS["OW_SnowCap"] = (0.92, 0.94, 0.96, 1)
LANTERN_MAT_INDEX = 12  # posição de OW_LanternGlow na lista de materiais de construção
LANTERN_EMISSION_STRENGTH = 8.0

# v0.13: atlas único das construções. As 12 superfícies não-emissivas de uma
# casa (paredes, telhados, madeira, pedra, porta e vidro) viram células de uma
# só textura/material, então cada construção exporta 2 primitivas (atlas +
# lanterna emissiva) em vez de ~8. Cada célula guarda 2x2 repetições do padrão
# de 256px; o UV de cada face é remapeado para dentro da célula.
BUILDING_ATLAS_MATERIALS = [
    "OW_PlasterIvory", "OW_PlasterOchre", "OW_PlasterRose", "OW_TimberPlaster",
    "OW_StoneLight", "OW_RoofThatch", "OW_RoofTile", "OW_RoofSlate",
    "OW_Wood", "OW_Stone", "OW_EntranceDark", "OW_WindowGlass",
]
BUILDING_ATLAS_COLS = 4
BUILDING_ATLAS_ROWS = 4
BUILDING_ATLAS_CELL = 512
BUILDING_ATLAS_REPEATS = 2.0
BUILDING_ATLAS_NAME = "OW_BuildingAtlas"

# Funções de povoação (Brumaférrea): o tamanho define escala, a função define a forma.
SETTLEMENT_ARCHETYPE_LABELS = {
    "urban_core": "Centro urbano principal",
    "frontier_town": "Cidade de fronteira",
    "production_village": "Vila de produção",
    "roadside_post": "Posto de estrada",
    "ruin": "Assentamento em ruínas",
}
# Archetype -> (material da muralha, altura). Só centros e fronteiras são fortificados.
WALLED_ARCHETYPES = {"urban_core": ("stone", 3.4), "frontier_town": ("palisade", 3.0)}
WALL_GATE_HALF_WIDTH = 6.0  # metros de muralha abertos em cada portão (estrada)
PLAIN_ROLES = {"barn", "stable", "depot"}   # sem janelas: celeiro, estábulo, depósito
TOWER_ROLES = {"lookout", "mill"}           # torre de vigia e moinho
CIVIC_ROLES = {"town_hall", "temple", "library", "inn", "infirmary", "guard_post", "shelter"}


SETTLEMENT_PREFIXES = [
    "Ash", "Briar", "Cinder", "Dun", "Elder", "Falcon", "Grey", "High",
    "Iron", "Kings", "Oak", "Raven", "Silver", "Stone", "Thorn", "West",
    "Winter", "Wolf", "Alder", "Black", "Fox", "Green", "Morrow", "Red",
]
SETTLEMENT_SUFFIXES = [
    "ford", "mere", "watch", "haven", "wick", "hold", "bridge", "fall",
    "stead", "cross", "hollow", "crest", "barrow", "field", "keep", "reach",
    "brook", "gate", "ridge", "moor", "market", "rest", "hearth", "vale",
]
POI_TYPES = ["ruins", "dungeon", "shrine", "watchtower", "camp", "cave"]
POI_LABELS = {
    "ruins": "Ruínas",
    "dungeon": "Entrada de masmorra",
    "shrine": "Santuário",
    "watchtower": "Torre de vigia",
    "camp": "Acampamento",
    "cave": "Caverna",
}
BIOME_SETTLEMENT_BONUS = {
    "Grassland": 0.35, "ForestFloor": 0.18, "Beach": 0.08, "Marsh": -0.30,
    "Desert": -0.15, "Rock": -0.35, "Snow": -0.70, "OceanFloor": -5.0,
}
POI_BIOME_AFFINITY = {
    "ruins": {"Grassland": 1.0, "Desert": 1.0, "Marsh": 0.7, "ForestFloor": 0.5},
    "dungeon": {"ForestFloor": 0.9, "Rock": 1.0, "Marsh": 0.7},
    "shrine": {"Snow": 0.9, "Rock": 0.6, "ForestFloor": 0.6, "Grassland": 0.4},
    "watchtower": {"Grassland": 0.6, "Rock": 0.6, "Beach": 0.5},
    "camp": {"Grassland": 1.0, "ForestFloor": 0.9, "Desert": 0.6},
    "cave": {"Rock": 1.0, "Snow": 0.7, "ForestFloor": 0.4},
}


# -----------------------------------------------------------------------------
# General utilities


def clamp(value, low, high):
    return max(low, min(high, value))


def smoothstep01(value):
    value = clamp(value, 0.0, 1.0)
    return value * value * (3.0 - 2.0 * value)


def fractal2d(x, y, scale, offset_x, offset_y, seed_z, octaves=4):
    scale = max(0.001, scale)
    return noise.fractal(
        Vector((x / scale + offset_x, y / scale + offset_y, seed_z)),
        1.0, 2.0, octaves,
    )


def ridged2d(x, y, scale, offset_x, offset_y, seed_z, octaves=3):
    """Ridged multifractal in [0, 1]; produces continuous chains of crests."""
    scale = max(0.001, scale)
    total, amp, freq, norm, weight = 0.0, 1.0, 1.0, 0.0, 1.0
    for octave in range(octaves):
        v = noise.noise(Vector((x / scale * freq + offset_x,
                                y / scale * freq + offset_y,
                                seed_z + octave * 1.731)))
        r = 1.0 - abs(v)
        r *= r
        r *= weight
        weight = clamp(r * 1.6, 0.0, 1.0)
        total += r * amp
        norm += amp
        amp *= 0.5
        freq *= 2.03
    return total / norm if norm > 0 else 0.0


def ensure_material(name, color, roughness=0.9, metallic=0.0):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
    mat.diffuse_color = color
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF") if mat.node_tree else None
    if bsdf:
        bsdf.inputs["Base Color"].default_value = color
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Metallic"].default_value = metallic
        if len(color) > 3 and color[3] < 1.0:
            # Sem isto o alfa some na exportação glTF e a água vira chapa opaca.
            bsdf.inputs["Alpha"].default_value = color[3]
            try:
                mat.blend_method = "BLEND"
            except Exception:
                pass
            try:
                mat.surface_render_method = "BLENDED"
            except Exception:
                pass
    return mat


def setup_terrain_road_blend(mat, base_color):
    """Terrain materials mix in road dirt from the OW_RoadMask vertex colour attribute.
    Roads are painted into the terrain, not a separate floating mesh."""
    nt = mat.node_tree
    if nt is None:
        return
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        return
    mix = nt.nodes.get("OW_RoadBlend")
    if mix is None:
        attr = nt.nodes.new("ShaderNodeAttribute")
        attr.name = "OW_RoadMaskAttr"
        attr.attribute_name = ROAD_MASK_ATTR
        attr.location = (bsdf.location.x - 600, bsdf.location.y)
        mix = nt.nodes.new("ShaderNodeMix")
        mix.name = "OW_RoadBlend"
        mix.data_type = "RGBA"
        mix.blend_type = "MIX"
        mix.location = (bsdf.location.x - 300, bsdf.location.y)
        nt.links.new(attr.outputs["Fac"], mix.inputs[0])
        nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    mix.inputs[6].default_value = base_color
    mix.inputs[7].default_value = ROAD_COLOR


def _set_emissive(mat, color, strength):
    bsdf = mat.node_tree.nodes.get("Principled BSDF") if mat.node_tree else None
    if bsdf:
        bsdf.inputs["Emission Color"].default_value = color
        bsdf.inputs["Emission Strength"].default_value = strength


# -----------------------------------------------------------------------------
# v0.7: natural surfaces, climate and snow, textured vegetation (all generated in code)

ROCK_SURFACE = (0.36, 0.34, 0.31)
SNOW_SURFACE = (0.90, 0.92, 0.94)
DRY_GRASS = (0.42, 0.38, 0.19)
CANOPY_MATERIALS = ["OW_Leaves_A", "OW_Leaves_B", "OW_Leaves_C", "OW_Pine", "OW_SnowCap", "OW_Stone"]
LEAF_TINTS = {
    "OW_Leaves_A": (0.86, 1.0, 0.80),
    "OW_Leaves_B": (1.0, 0.90, 0.60),
    "OW_Leaves_C": (0.80, 0.93, 0.74),
}


def _mix3(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def climate_temperature(height, y, half, temp_noise, settings):
    """0..1 temperature: falls with latitude and altitude; climate_coldness shifts the whole world."""
    cold = float(getattr(settings, "climate_coldness", 0.4))
    return clamp(0.92 - abs(y / half) * 0.34 - max(0.0, height - settings.sea_level) / 245.0
                 + temp_noise * 0.10 - (cold - 0.4) * 1.0, 0.0, 1.0)


def snow_cover(height, slope, temp, settings):
    """0..1 snow on the ground: cold, high and flat places keep snow; steep faces shed it."""
    sea = settings.sea_level
    if height < sea + 6.0:
        return 0.0
    frost = smoothstep01((0.36 - temp) / 0.22)
    altitude = smoothstep01((height - sea - 40.0) / 60.0)
    flatness = 1.0 - smoothstep01((slope - 0.35) / 0.35)
    return clamp((frost * 0.75 + altitude * 0.55) * (0.35 + 0.65 * flatness), 0.0, 1.0)


def build_climate_grids(heights, slopes, temp_noise, half, spacing, settings):
    n = len(heights)
    ws = settings.world_size
    temp = [[0.0] * n for _ in range(n)]
    snow = [[0.0] * n for _ in range(n)]
    tone = [[0.0] * n for _ in range(n)]
    for i in range(n):
        x = -half + i * spacing
        for j in range(n):
            y = -half + j * spacing
            t = climate_temperature(heights[i][j], y, half, temp_noise[i][j], settings)
            temp[i][j] = t
            snow[i][j] = snow_cover(heights[i][j], slopes[i][j], t, settings)
            # Slow regional variation: clearings, dry patches and tree groves follow it.
            tone[i][j] = fractal2d(x, y, ws * 0.11, 311.7, -208.4, 4.2, 3)
    return {"temp": temp, "snow": snow, "tone": tone}


def thermal_erosion(heights, settings, half, spacing, iterations=3):
    """Talus relaxation: steep land sheds material to its lowest neighbour.
    Cells never cross the sea level, so the coastline is preserved."""
    n = len(heights)
    sl = settings.sea_level
    talus = spacing * 0.7
    for _ in range(max(0, int(iterations))):
        moves = []
        for i in range(1, n - 1):
            row = heights[i]
            for j in range(1, n - 1):
                h = row[j]
                if h <= sl:
                    continue
                best_drop = 0.0
                target = None
                for ni, nj in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                    hn = heights[ni][nj]
                    if hn <= sl:
                        continue
                    drop = h - hn
                    if drop > best_drop:
                        best_drop = drop
                        target = (ni, nj)
                if target is None or best_drop <= talus:
                    continue
                move = min((best_drop - talus) * 0.25, (h - sl) * 0.45)
                if move > 0.0:
                    moves.append((i, j, target[0], target[1], move))
        for si, sj, ti, tj, move in moves:
            heights[si][sj] -= move
            heights[ti][tj] += move


def _random_table(size, seed):
    return [_texture_hash(k % size, k // size, seed) for k in range(size * size)]


def _table_sample(table, size, u, v):
    """Smooth, periodic bilinear lookup in a size x size random table. Returns 0..1."""
    gx = u
    gy = v
    ix = int(math.floor(gx))
    iy = int(math.floor(gy))
    fx = gx - ix
    fy = gy - iy
    fx = fx * fx * (3.0 - 2.0 * fx)
    fy = fy * fy * (3.0 - 2.0 * fy)
    x0 = ix % size
    x1 = (x0 + 1) % size
    y0 = iy % size
    y1 = (y0 + 1) % size
    a = table[y0 * size + x0]
    b = table[y0 * size + x1]
    c = table[y1 * size + x0]
    d = table[y1 * size + x1]
    top = a + (b - a) * fx
    bot = c + (d - c) * fx
    return top + (bot - top) * fy


def _surface_grid_colors(biomes, slopes, climate, settings, palette):
    """Per-grid-cell ground colour: biome palette, dry patches, bare rock on slopes, snow cover."""
    n = len(biomes)
    tone_grid = climate["tone"] if climate else None
    snow_grid = climate["snow"] if climate else None
    out = [[None] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            biome = biomes[i][j]
            col = tuple(palette.get(biome, palette["Grassland"]))
            tone = clamp(tone_grid[i][j], -1.0, 1.0) if tone_grid else 0.0
            if biome in ("Grassland", "ForestFloor"):
                dry = smoothstep01((tone - 0.12) / 0.45) * (0.6 if biome == "Grassland" else 0.3)
                col = _mix3(col, DRY_GRASS, dry)
            col = tuple(clamp(c + tone * 0.05, 0.0, 1.0) for c in col)
            if biome not in ("OceanFloor", "Beach", "Marsh"):
                slope = slopes[i][j] if slopes else 0.0
                col = _mix3(col, ROCK_SURFACE, smoothstep01((slope - 0.30) / 0.30) * 0.85)
            if snow_grid is not None and biome not in ("OceanFloor", "Beach"):
                col = _mix3(col, SNOW_SURFACE, smoothstep01(clamp(snow_grid[i][j] * 1.25, 0.0, 1.0)))
            out[i][j] = col
    return out


# ---- Procedural pattern images (packed PNGs, so glTF/GLB export keeps them) ----

def _pnoise(u, v, px, py, seed):
    """Smooth periodic value noise in [0, 1]; px/py are lattice periods along u and v."""
    gx = u * px
    gy = v * py
    ix = int(math.floor(gx))
    iy = int(math.floor(gy))
    fx = gx - ix
    fy = gy - iy
    fx = fx * fx * (3.0 - 2.0 * fx)
    fy = fy * fy * (3.0 - 2.0 * fy)
    x0 = ix % px
    x1 = (x0 + 1) % px
    y0 = iy % py
    y1 = (y0 + 1) % py
    a = _texture_hash(x0, y0, seed)
    b = _texture_hash(x1, y0, seed)
    c = _texture_hash(x0, y1, seed)
    d = _texture_hash(x1, y1, seed)
    top = a + (b - a) * fx
    bot = c + (d - c) * fx
    return top + (bot - top) * fy


def _bark_pixel(u, v):
    fibre = _pnoise(u, v, 20, 2, 611)
    fine = _pnoise(u, v, 40, 4, 613)
    fis = _pnoise(u, v, 6, 10, 617)
    crack = clamp((1.0 - abs(2.0 * fis - 1.0) - 0.84) * 6.0, 0.0, 1.0)
    t = clamp(0.5 + (fibre - 0.5) * 0.9 + (fine - 0.5) * 0.35, 0.0, 1.0)
    r = 0.17 + 0.20 * t
    g = 0.13 + 0.16 * t
    b = 0.10 + 0.12 * t
    shade = 1.0 - 0.6 * crack
    return (r * shade, g * shade, b * shade)


def _leaf_pixel(u, v):
    """Leaf clusters: elliptical leaves in a periodic 6x6 cell grid, veins, and dark gaps between them."""
    grid = 6
    gx = u * grid
    gy = v * grid
    ix = int(math.floor(gx))
    iy = int(math.floor(gy))
    best = 1e9
    best_along = 0.0
    best_across = 0.0
    best_tone = 0.5
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            cx = ix + di
            cy = iy + dj
            wx = cx % grid
            wy = cy % grid
            r1 = _texture_hash(wx, wy, 701)
            r2 = _texture_hash(wx, wy, 702)
            r3 = _texture_hash(wx, wy, 703)
            r4 = _texture_hash(wx, wy, 704)
            lx = cx + 0.2 + 0.6 * r1
            ly = cy + 0.2 + 0.6 * r2
            ang = r3 * math.pi
            dx = gx - lx
            dy = gy - ly
            ca = math.cos(ang)
            sa = math.sin(ang)
            along = (dx * ca + dy * sa) / 0.78
            across = (-dx * sa + dy * ca) / 0.36
            d = math.sqrt(along * along + across * across)
            if d < best:
                best = d
                best_along = along
                best_across = across
                best_tone = r4
    t = best_tone
    body = 1.0 - 0.28 * min(1.0, best)
    vein = 1.22 if (abs(best_across) < 0.12 and abs(best_along) < 0.85) else 1.0
    gap = smoothstep01((best - 1.0) / 0.2)
    r = (0.09 + 0.07 * t) * body * vein
    g = (0.26 + 0.14 * t) * body * vein
    b = (0.08 + 0.04 * t) * body * vein
    return (r * (1.0 - gap) + 0.03 * gap,
            g * (1.0 - gap) + 0.06 * gap,
            b * (1.0 - gap) + 0.03 * gap)


def _pine_pixel(u, v):
    streak = _pnoise(u, v, 48, 6, 801)
    fine = _pnoise(u, v, 96, 12, 803)
    dark = _pnoise(u, v, 8, 8, 805)
    t = clamp(0.5 + (streak - 0.5) * 0.9 + (fine - 0.5) * 0.4, 0.0, 1.0)
    shade = 0.72 + 0.4 * dark
    return ((0.04 + 0.05 * t) * shade, (0.15 + 0.09 * t) * shade, (0.08 + 0.04 * t) * shade)


def _packed_pattern_image(name, res, pixel_fn):
    image = bpy.data.images.new(name, width=res, height=res, alpha=False, float_buffer=False)
    image.file_format = "PNG"
    try:
        image.colorspace_settings.name = "sRGB"
    except Exception:
        pass
    pixels = array("f", [0.0]) * (res * res * 4)
    inv = 1.0 / res
    for y in range(res):
        v = (y + 0.5) * inv
        for x in range(res):
            r, g, b = pixel_fn((x + 0.5) * inv, v)
            off = (y * res + x) * 4
            pixels[off] = clamp(r, 0.0, 1.0)
            pixels[off + 1] = clamp(g, 0.0, 1.0)
            pixels[off + 2] = clamp(b, 0.0, 1.0)
            pixels[off + 3] = 1.0
    image.pixels.foreach_set(pixels)
    image.update()
    try:
        image.pack()
    except Exception:
        pass
    image.use_fake_user = True
    return image


def _attach_pattern_material(material, image, tint=None, roughness=0.9):
    material.use_nodes = True
    nt = material.node_tree
    nt.nodes.clear()
    output = nt.nodes.new("ShaderNodeOutputMaterial")
    output.location = (620, 0)
    principled = nt.nodes.new("ShaderNodeBsdfPrincipled")
    principled.location = (300, 0)
    principled.inputs["Roughness"].default_value = roughness
    texcoord = nt.nodes.new("ShaderNodeTexCoord")
    texcoord.location = (-820, 0)
    texture = nt.nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.extension = "REPEAT"
    texture.interpolation = "Linear"
    texture.location = (-520, 0)
    nt.links.new(texcoord.outputs["UV"], texture.inputs["Vector"])
    colour = texture.outputs["Color"]
    if tint is not None:
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs[0].default_value = 1.0
        mix.inputs[7].default_value = (tint[0], tint[1], tint[2], 1.0)
        mix.location = (-220, 0)
        nt.links.new(colour, mix.inputs[6])
        colour = mix.outputs[2]
    nt.links.new(colour, principled.inputs["Base Color"])
    nt.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    for node in nt.nodes:
        node.select = False
    texture.select = True
    nt.nodes.active = texture
    material["ow_texture_pattern"] = image.name


def _ensure_vegetation_materials(seed=0):
    tag = int(seed or 0)
    count = len(bpy.data.images)
    bark_img = _packed_pattern_image(f"OW_BarkTex_{tag}_{count:03d}", 256, _bark_pixel)
    leaf_img = _packed_pattern_image(f"OW_LeafTex_{tag}_{count + 1:03d}", 256, _leaf_pixel)
    pine_img = _packed_pattern_image(f"OW_PineTex_{tag}_{count + 2:03d}", 256, _pine_pixel)

    def mat(name):
        return bpy.data.materials.get(name) or ensure_material(name, EXTRA_MATERIALS[name])

    _attach_pattern_material(mat("OW_Trunk"), bark_img, None, 0.92)
    for name, tint in LEAF_TINTS.items():
        _attach_pattern_material(mat(name), leaf_img, tint, 0.8)
    _attach_pattern_material(mat("OW_Pine"), pine_img, None, 0.85)
    snow = mat("OW_SnowCap")
    snow.diffuse_color = EXTRA_MATERIALS["OW_SnowCap"]
    bsdf = snow.node_tree.nodes.get("Principled BSDF") if snow.node_tree else None
    if bsdf:
        bsdf.inputs["Roughness"].default_value = 0.7


# ---- Mesh builder for vegetation (per-vertex UVs, material index per face) ----

class _MeshBuilder:
    def __init__(self):
        self.verts = []
        self.faces = []
        self.uvs = []
        self.mats = []

    def vert(self, p, uv):
        self.verts.append((float(p[0]), float(p[1]), float(p[2])))
        self.uvs.append((float(uv[0]), float(uv[1])))
        return len(self.verts) - 1

    def face(self, idx, mat):
        self.faces.append(tuple(idx))
        self.mats.append(int(mat))


def _unit(v):
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / length, v[1] / length, v[2] / length)


_ICO_CACHE = {}


def _icosphere(level=1):
    if level in _ICO_CACHE:
        return _ICO_CACHE[level]
    t = (1.0 + 5.0 ** 0.5) / 2.0
    verts = [_unit(v) for v in [
        (-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t),
        (0, -1, -t), (0, 1, -t), (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]]
    faces = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4),
             (11, 10, 2), (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8),
             (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    for _ in range(level):
        mids = {}
        new_faces = []
        for a, b, c in faces:
            ab = _ico_mid(verts, mids, a, b)
            bc = _ico_mid(verts, mids, b, c)
            ca = _ico_mid(verts, mids, c, a)
            new_faces += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        faces = new_faces
    _ICO_CACHE[level] = (verts, faces)
    return _ICO_CACHE[level]


def _ico_mid(verts, mids, a, b):
    key = (a, b) if a < b else (b, a)
    if key not in mids:
        pa, pb = verts[a], verts[b]
        verts.append(_unit(((pa[0] + pb[0]) * 0.5, (pa[1] + pb[1]) * 0.5, (pa[2] + pb[2]) * 0.5)))
        mids[key] = len(verts) - 1
    return mids[key]


def _add_blob(bld, cx, cy, cz, rx, ry, rz, mat, rng, lumpy=0.18, uv_scale=5.0, level=1):
    """Lumpy ellipsoid crown (icosphere with per-vertex jitter)."""
    dirs, faces = _icosphere(level)
    jitter = [1.0 + rng.uniform(-lumpy, lumpy) for _ in dirs]
    ids = []
    for k, d in enumerate(dirs):
        j = jitter[k]
        p = (cx + d[0] * rx * j, cy + d[1] * ry * j, cz + d[2] * rz * j)
        u = (0.5 + math.atan2(d[1], d[0]) / math.tau) * uv_scale
        v = (0.5 - math.asin(clamp(d[2], -1.0, 1.0)) / math.pi) * uv_scale
        ids.append(bld.vert(p, (u, v)))
    for a, b, c in faces:
        bld.face((ids[a], ids[b], ids[c]), mat)


def _add_cone(bld, cx, cy, z0, r0, r1, height, sides, mat, rng, jitter=0.08):
    """Cone or frustum. r1 = 0 makes a pointed apex."""
    phase = rng.uniform(0.0, math.tau)
    base = []
    top = []
    for k in range(sides + 1):
        a = phase + math.tau * k / sides
        ca, sa = math.cos(a), math.sin(a)
        j0 = 1.0 + rng.uniform(-jitter, jitter)
        base.append(bld.vert((cx + ca * r0 * j0, cy + sa * r0 * j0, z0),
                             (k / sides, 0.0)))
        if r1 > 0.0:
            j1 = 1.0 + rng.uniform(-jitter, jitter)
            top.append(bld.vert((cx + ca * r1 * j1, cy + sa * r1 * j1, z0 + height),
                                (k / sides, height * 0.25)))
    if r1 > 0.0:
        for k in range(sides):
            bld.face((base[k], base[k + 1], top[k + 1], top[k]), mat)
    else:
        apex = bld.vert((cx, cy, z0 + height), (0.5, 1.0))
        for k in range(sides):
            bld.face((base[k], base[k + 1], apex), mat)


def _add_trunk(bld, x, y, z0, height, radius, rng, sides=5):
    """Tapered trunk with root flare and a slight lean; bark UVs wrap around the circumference."""
    lean = rng.uniform(0.0, math.tau)
    amount = rng.uniform(0.0, 0.12) * height
    lx, ly = math.cos(lean) * amount, math.sin(lean) * amount
    rings = []
    for f, rf in ((0.0, 1.35), (1.0, 0.58)):
        zz = z0 + height * f
        ox, oy = lx * f * f, ly * f * f
        ring = []
        for k in range(sides + 1):
            a = math.tau * k / sides
            r = radius * rf * (1.0 + rng.uniform(-0.08, 0.08))
            ring.append(bld.vert((x + ox + math.cos(a) * r, y + oy + math.sin(a) * r, zz),
                                 (k / sides, height * f * 0.4)))
        rings.append(ring)
    for lower, upper in zip(rings[:-1], rings[1:]):
        for k in range(sides):
            bld.face((lower[k], lower[k + 1], upper[k + 1], upper[k]), 0)
    top = bld.vert((x + lx, y + ly, z0 + height), (0.5, height * 0.4))
    ring = rings[-1]
    for k in range(sides):
        bld.face((ring[k], ring[k + 1], top), 0)


def _add_pine(bld, x, y, z0, tree_h, crown_r, rng, snowy):
    tiers = 3
    for t in range(tiers):
        base_z = z0 + tree_h * (0.18 + 0.14 * t)
        tier_h = tree_h * (0.44 - 0.06 * t)
        radius = crown_r * (1.0 - 0.16 * t) * rng.uniform(0.9, 1.1)
        _add_cone(bld, x, y, base_z, radius, 0.0, tier_h, 6, 3, rng, jitter=0.14)
        if snowy:
            f = 0.5
            _add_cone(bld, x, y, base_z + tier_h * f, radius * (1.0 - f) * 1.04, 0.0,
                      tier_h * (1.0 - f), 6, 4, rng, jitter=0.05)


def _add_broadleaf(bld, x, y, z_crown, tree_h, crown_r, rng, snowy):
    # v0.13.1: floresta densa pede árvore barata — 3 bolhas nível 0 maiores
    # leem como copa cheia de longe e custam 1/4 dos triângulos do nível 1.
    for k in range(3):
        ang = rng.uniform(0.0, math.tau)
        dist = crown_r * rng.uniform(0.0, 0.5)
        cx = x + math.cos(ang) * dist
        cy = y + math.sin(ang) * dist
        cz = z_crown + rng.uniform(-0.08, 0.16) * tree_h
        rx = crown_r * rng.uniform(0.72, 0.98)
        rz = rx * rng.uniform(0.7, 0.9)
        _add_blob(bld, cx, cy, cz, rx, rx, rz, rng.randrange(3), rng,
                  lumpy=0.22, level=0)
        if snowy:
            _add_blob(bld, cx, cy, cz + rz * 0.55, rx * 0.7, rx * 0.7, rz * 0.4, 4, rng, lumpy=0.08)


def _apply_vertex_uvs(obj, uvs, name="UVMap"):
    mesh = obj.data
    if not uvs or len(mesh.loops) == 0:
        return
    layer = mesh.uv_layers.new(name=name)
    flat = array("f", [0.0]) * (len(mesh.loops) * 2)
    for k, loop in enumerate(mesh.loops):
        uv = uvs[loop.vertex_index]
        flat[2 * k] = uv[0]
        flat[2 * k + 1] = uv[1]
    layer.data.foreach_set("uv", flat)


# -----------------------------------------------------------------------------
# v0.8: cave systems. A hole in the surface leads into a roofed second layer in the
# same world. The surface stays a heightfield; each cave is a fine local lattice
# (CAVE_CELL metres) with its own floor, roof and walls.

CAVE_CELL = 2.0
CAVE_OPEN_CLEARANCE = 0.8   # ground this close to the roof means the cell is open to the sky
CAVE_ROOF_CLEARANCE = 0.6   # roofs never poke above the terrain
CAVE_MIN_HEAD = 1.5         # minimum headroom for a roofed cell


def _nearest_cave_node(nodes, x, y):
    best_k, best_v = 0, 1e18
    for k, nd in enumerate(nodes):
        v = math.hypot(x - nd["x"], y - nd["y"]) - nd["radius"]
        if v < best_v:
            best_v, best_k = v, k
    return best_k, best_v


def _plan_cave_walk(x0, y0, kind, heights, half, spacing, settings, rng):
    """Random-walk centreline with depth and chamber profile. Gullies run into the hill;
    sinkholes start with a vertical shaft and then turn into passages."""
    sea = settings.sea_level
    ground0 = sample_terrain(heights, x0, y0, half, spacing)
    if kind == "gully":
        gx = (sample_terrain(heights, x0 + spacing, y0, half, spacing)
              - sample_terrain(heights, x0 - spacing, y0, half, spacing))
        gy = (sample_terrain(heights, x0, y0 + spacing, half, spacing)
              - sample_terrain(heights, x0, y0 - spacing, half, spacing))
        heading = math.atan2(gy, gx) if math.hypot(gx, gy) > 1e-6 else rng.uniform(0.0, math.tau)
    else:
        heading = rng.uniform(0.0, math.tau)
    length = float(settings.cave_length)
    depth_max = rng.uniform(10.0, 16.0)
    shaft_len = 6.0 if kind == "sinkhole" else 0.0
    step = 3.0
    nodes = []
    x, y, s = x0, y0, 0.0
    while s <= length:
        if kind == "gully":
            depth = 1.5 + s * 0.22
        else:
            depth = 4.0 + s * 0.5
        depth = min(depth, depth_max)
        floor_z = max(ground0 - depth, sea + 1.0)
        shaft = s < shaft_len
        chamber = (not shaft) and s > 12.0 and rng.random() < 0.12
        if chamber:
            radius, height = 4.2, 6.0
        elif shaft:
            radius, height = 2.4, 6.0
        else:
            radius, height = 2.2, 3.2
        nodes.append({"x": x, "y": y, "floor": floor_z, "height": height,
                      "radius": radius, "shaft": shaft})
        if abs(x) > half * 0.92 or abs(y) > half * 0.92:
            break
        heading += rng.gauss(0.0, 0.25)
        x += math.cos(heading) * step
        y += math.sin(heading) * step
        s += step
    return nodes if len(nodes) >= 6 else None


def _build_cave_grid(nodes, heights, half, spacing, settings):
    """Samples the walk onto a fine lattice: cell masks (0 none, 1 roofed, 2 open) and
    corner heights for floor, roof and terrain."""
    xs = [nd["x"] for nd in nodes]
    ys = [nd["y"] for nd in nodes]
    pad = max(nd["radius"] for nd in nodes) + 4.0
    ox = min(xs) - pad
    oy = min(ys) - pad
    NX = int(math.ceil((max(xs) + pad - ox) / CAVE_CELL)) + 1
    NY = int(math.ceil((max(ys) + pad - oy) / CAVE_CELL)) + 1
    C = CAVE_CELL
    fl = [[0.0] * (NY + 1) for _ in range(NX + 1)]
    ce = [[0.0] * (NY + 1) for _ in range(NX + 1)]
    gr = [[0.0] * (NY + 1) for _ in range(NX + 1)]
    for a in range(NX + 1):
        px = ox + a * C
        for b in range(NY + 1):
            py = oy + b * C
            k, _ = _nearest_cave_node(nodes, px, py)
            nd = nodes[k]
            g = sample_terrain(heights, px, py, half, spacing)
            roof = min(nd["floor"] + nd["height"], g - CAVE_ROOF_CLEARANCE)
            floor_z = nd["floor"]
            if roof - floor_z < CAVE_MIN_HEAD:
                floor_z = roof - CAVE_MIN_HEAD
            fl[a][b] = floor_z
            ce[a][b] = roof
            gr[a][b] = g
    mask = [[0] * NY for _ in range(NX)]
    open_cells = 0
    for a in range(NX):
        cx = ox + (a + 0.5) * C
        for b in range(NY):
            cy = oy + (b + 0.5) * C
            k, v = _nearest_cave_node(nodes, cx, cy)
            if v > 0.0:
                continue
            nd = nodes[k]
            g = sample_terrain(heights, cx, cy, half, spacing)
            is_open = nd["shaft"] or (g - (nd["floor"] + nd["height"])) < CAVE_OPEN_CLEARANCE
            mask[a][b] = 2 if is_open else 1
            if is_open:
                open_cells += 1
    return {"ox": ox, "oy": oy, "c": C, "NX": NX, "NY": NY, "mask": mask,
            "fl": fl, "ce": ce, "gr": gr, "open_cells": open_cells, "nodes": len(nodes)}


def plan_cave_systems(heights, biomes, slopes, settlements, road_mask, river_dist, settings, half, spacing, rng):
    count = int(getattr(settings, "cave_count", 0))
    if count <= 0:
        return []
    n = len(heights)
    sea = settings.sea_level
    caves = []
    centres = []
    for _ in range(600):
        if len(caves) >= count:
            break
        i = rng.randrange(4, n - 4)
        j = rng.randrange(4, n - 4)
        if heights[i][j] < sea + 8.0 or biomes[i][j] in ("Beach", "OceanFloor", "Marsh", "Snow", "Desert"):
            continue
        sl = slopes[i][j]
        if 0.12 < sl < 0.5:
            kind = "gully"
        elif sl <= 0.12:
            kind = "sinkhole"
        else:
            continue
        x = -half + i * spacing
        y = -half + j * spacing
        if any(math.hypot(x - cx, y - cy) < 80.0 for cx, cy in centres):
            continue
        if settlements and any(math.hypot(x - s[2], y - s[3]) < 60.0 for s in settlements):
            continue
        if river_dist is not None and river_dist[i][j] < 25.0:
            continue
        if road_mask is not None and any(
                road_mask[ii][jj] > 0.05
                for ii in range(max(0, i - 6), min(n, i + 7))
                for jj in range(max(0, j - 6), min(n, j + 7))):
            continue
        nodes = _plan_cave_walk(x, y, kind, heights, half, spacing, settings, rng)
        if not nodes:
            continue
        cave = _build_cave_grid(nodes, heights, half, spacing, settings)
        if cave["open_cells"] == 0:
            continue
        cave["kind"] = kind
        cave["entrance"] = (x, y)
        caves.append(cave)
        centres.append((x, y))
    return caves


def _cave_hole_mask(caves, n, half, spacing):
    """Terrain quads whose centre sits next to an open cave cell are removed,
    so the surface gets a real opening."""
    q = n - 1
    hole = [[False] * q for _ in range(q)]
    thr = spacing * 0.5 + 1e-3
    for cave in caves:
        C = cave["c"]
        opens = [(cave["ox"] + (a + 0.5) * C, cave["oy"] + (b + 0.5) * C)
                 for a in range(cave["NX"]) for b in range(cave["NY"]) if cave["mask"][a][b] == 2]
        if not opens:
            continue
        xs = [p[0] for p in opens]
        ys = [p[1] for p in opens]
        i_lo = max(0, int(math.floor((min(xs) + half) / spacing)) - 1)
        i_hi = min(q - 1, int(math.ceil((max(xs) + half) / spacing)))
        j_lo = max(0, int(math.floor((min(ys) + half) / spacing)) - 1)
        j_hi = min(q - 1, int(math.ceil((max(ys) + half) / spacing)))
        for i in range(i_lo, i_hi + 1):
            qx = -half + (i + 0.5) * spacing
            for j in range(j_lo, j_hi + 1):
                qy = -half + (j + 0.5) * spacing
                for px, py in opens:
                    if abs(px - qx) <= thr and abs(py - qy) <= thr:
                        hole[i][j] = True
                        break
    return hole


def _cave_quad(verts, faces, mats, p0, p1, p2, p3, want, mat):
    """Adds a quad oriented so its normal points along `want` (into the cave)."""
    ax, ay, az = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    bx, by, bz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
    nx = ay * bz - az * by
    ny = az * bx - ax * bz
    nz = ax * by - ay * bx
    base = len(verts)
    verts.extend([p0, p1, p2, p3])
    if nx * want[0] + ny * want[1] + nz * want[2] < 0.0:
        faces.append((base, base + 3, base + 2, base + 1))
    else:
        faces.append((base, base + 1, base + 2, base + 3))
    mats.append(mat)


def _cave_mesh_data(cave):
    """Floor (dirt), roof and walls (stone) for one cave, as a single mesh."""
    verts, faces, mats = [], [], []
    NX, NY, C, mask = cave["NX"], cave["NY"], cave["c"], cave["mask"]
    fl, ce, gr = cave["fl"], cave["ce"], cave["gr"]
    ox, oy = cave["ox"], cave["oy"]

    def P(a, b, z):
        return (ox + a * C, oy + b * C, z)

    for a in range(NX):
        for b in range(NY):
            m = mask[a][b]
            if not m:
                continue
            _cave_quad(verts, faces, mats,
                       P(a, b, fl[a][b]), P(a + 1, b, fl[a + 1][b]),
                       P(a + 1, b + 1, fl[a + 1][b + 1]), P(a, b + 1, fl[a][b + 1]),
                       (0.0, 0.0, 1.0), 1)
            if m == 1:
                _cave_quad(verts, faces, mats,
                           P(a, b, ce[a][b]), P(a + 1, b, ce[a + 1][b]),
                           P(a + 1, b + 1, ce[a + 1][b + 1]), P(a, b + 1, ce[a][b + 1]),
                           (0.0, 0.0, -1.0), 0)
            # Walls on the four sides (each boundary once, from the side that owns it).
            for da, db, ca, cb in ((-1, 0, (a, b), (a, b + 1)), (1, 0, (a + 1, b), (a + 1, b + 1)),
                                   (0, -1, (a, b), (a + 1, b)), (0, 1, (a, b + 1), (a + 1, b + 1))):
                na, nb = a + da, b + db
                nm = mask[na][nb] if (0 <= na < NX and 0 <= nb < NY) else 0
                if nm == 0:
                    top_src = gr if m == 2 else ce
                    want = (-da, -db, 0.0)
                elif m == 1 and nm == 2:
                    top_src = ce
                    want = (da, db, 0.0)
                else:
                    continue
                (ia, ib), (ja, jb) = ca, cb
                bot_a, bot_b = fl[ia][ib], fl[ja][jb]
                top_a = max(top_src[ia][ib], bot_a + 0.5)
                top_b = max(top_src[ja][jb], bot_b + 0.5)
                _cave_quad(verts, faces, mats,
                           P(ia, ib, bot_a), P(ja, jb, bot_b),
                           P(ja, jb, top_b), P(ia, ib, top_a),
                           want, 0)
    return verts, faces, mats


def _cave_open_at(cave, x, y):
    C = cave["c"]
    a = int(math.floor((x - cave["ox"]) / C))
    b = int(math.floor((y - cave["oy"]) / C))
    if 0 <= a < cave["NX"] and 0 <= b < cave["NY"]:
        return cave["mask"][a][b] == 2
    return False




def ensure_all_materials(seed=0):
    all_mats = {}
    for variants in BIOME_VARIANTS.values():
        for name, color in variants:
            all_mats[name] = ensure_material(name, color)
            setup_terrain_road_blend(all_mats[name], color)
    for name, color in EXTRA_MATERIALS.items():
        roughness = 0.38 if name in ("OW_OceanWater", "OW_RiverWater") else 0.86
        all_mats[name] = ensure_material(name, color, roughness)
    _ensure_vegetation_materials(seed)
    glow = all_mats.get("OW_LanternGlow")
    if glow is not None:
        _set_emissive(glow, EXTRA_MATERIALS["OW_LanternGlow"], LANTERN_EMISSION_STRENGTH)
    # Real packed image maps are essential: face colours alone do not preserve the
    # building material appearance through glTF/GLB export into Godot.
    # v0.13: padrões usados só nas construções vivem no atlas; as texturas
    # individuais restantes são as de muralha/marcos/casa da bruxa.
    atlas_only = {"OW_PlasterIvory", "OW_PlasterOchre", "OW_PlasterRose",
                  "OW_TimberPlaster", "OW_RoofTile", "OW_RoofSlate", "OW_WallPlaster"}
    for material_name, (pattern, _uv_scale) in BUILDING_TEXTURE_SPECS.items():
        if material_name in atlas_only:
            continue
        material = all_mats.get(material_name)
        if material is not None:
            base = BUILDING_TEXTURE_COLORS.get(material_name, EXTRA_MATERIALS[material_name])
            _attach_tiled_texture(material, pattern, base, int(seed or 0))
    all_mats[BUILDING_ATLAS_NAME] = _ensure_building_atlas(seed)
    return all_mats



def _texture_hash(x, y, seed):
    """Stable integer hash, used only for variation between stone blocks."""
    v = (int(x) * 374761393 + int(y) * 668265263 + int(seed) * 1442695041) & 0xFFFFFFFF
    v = ((v ^ (v >> 13)) * 1274126177) & 0xFFFFFFFF
    v ^= v >> 16
    return (v & 0xFFFF) / 65535.0

def _periodic_texture_noise(x, y, res, seed, fine=False):
    """Smooth periodic value-noise with matching opposite edges and corners.

    The old pixel hash changed independently at the texture border, producing visible
    seams whenever the material used REPEAT. A wrapped lattice + smooth interpolation
    gives mottled surface variation while exactly repeating over the whole image tile.
    """
    period = max(1.0, float(res))
    grid = 32 if fine else 8
    gx = (x % res) / period * grid
    gy = (y % res) / period * grid
    ix, iy = int(math.floor(gx)), int(math.floor(gy))
    tx, ty = gx - ix, gy - iy
    tx = tx * tx * (3.0 - 2.0 * tx)
    ty = ty * ty * (3.0 - 2.0 * ty)

    x0, x1 = ix % grid, (ix + 1) % grid
    y0, y1 = iy % grid, (iy + 1) % grid
    v00 = _texture_hash(x0, y0, seed) - 0.5
    v10 = _texture_hash(x1, y0, seed) - 0.5
    v01 = _texture_hash(x0, y1, seed) - 0.5
    v11 = _texture_hash(x1, y1, seed) - 0.5
    a = v00 * (1.0 - tx) + v10 * tx
    b = v01 * (1.0 - tx) + v11 * tx
    return a * (1.0 - ty) + b * ty

def _building_texture_pixel(pattern, x, y, res, seed, base):
    # Normalize coordinates so the full motif and its variation repeat together.
    x %= res
    y %= res
    n = _periodic_texture_noise(x, y, res, seed, fine=False)
    fine = _periodic_texture_noise(x, y, res, seed + 17, fine=True)
    factor = 1.0 + n * 0.10 + fine * 0.035

    if pattern == "plaster":
        # Fine lime-plaster mottling, avoiding the previous broad diagonal streaks.
        factor = 0.98 + n * 0.075 + fine * 0.045
    elif pattern == "timber_plaster":
        # 128px half-timber module: pale lime plaster fields framed by dark beams.
        lx, ly = x % 128, y % 128
        is_beam = lx < 7 or ly < 6 or 60 <= lx < 66 or 42 <= ly < 46 or 84 <= ly < 88
        if is_beam:
            factor = 0.43 + n * 0.055 + fine * 0.025
        else:
            factor = 0.99 + n * 0.065 + fine * 0.035
    elif pattern in ("stone", "stone_light"):
        # Four 64px blocks across and eight 32px courses down tile cleanly at 256px.
        row = y // 32
        offset = 32 if row % 2 else 0
        local_x = (x + offset) % 64
        local_y = y % 32
        seam_y = local_y < 2
        seam_x = local_x < 2
        if seam_x or seam_y:
            factor = 0.43 + n * 0.025
        else:
            block_x = ((x + offset) % res) // 64
            block = _texture_hash(block_x, row % (res // 32), seed + 29)
            # Per-stone variation and a slight lit bevel make the masonry read as blocks.
            factor = (0.66 + block * 0.39) * (1.0 + n * 0.075 + fine * 0.04)
            if 2 <= local_y <= 4 or 2 <= local_x <= 4:
                factor *= 1.055
            if pattern == "stone_light":
                factor *= 1.075
    elif pattern == "wood":
        # Boards run horizontally; grooves, grain and board value changes repeat cleanly.
        row = y % 64
        plank_row = (y // 64) % 4
        grain_wave = math.sin(math.tau * (x / 64.0) + plank_row * math.tau / 4.0) * 0.045
        factor = 0.96 + n * 0.13 + grain_wave + fine * 0.045
        if row < 2 or row > 61:
            factor *= 0.55
        elif row in (7, 8, 25, 43):
            factor *= 0.80
        # Small long grain highlights are aligned with board length, not diagonal UV noise.
        grain = math.sin(math.tau * (x / 32.0) + (seed % 23) * 0.13)
        factor *= 1.0 + 0.035 * grain
    elif pattern == "thatch":
        # Staggered bundles: 16px straw lanes, 32px courses, no non-dividing periods.
        course = y // 32
        local_y = y % 32
        straw = (x + (8 if course % 2 else 0)) % 16
        factor = 0.96 + n * 0.14 + fine * 0.06
        if local_y < 2:
            factor *= 0.67
        elif local_y < 5:
            factor *= 1.045
        if straw < 2:
            factor *= 0.73
        elif straw < 5:
            factor *= 1.055
        elif straw > 13:
            factor *= 0.90
    elif pattern in ("tile", "slate"):
        # Roof tiles are broad, overlapping staggered shingles, not a square grid.
        row = y // 32
        local_y = y % 32
        offset = 32 if row % 2 else 0
        local_x = (x + offset) % 64
        tile_col = ((x + offset) % res) // 64
        tile_tone = _texture_hash(tile_col, row % (res // 32), seed + (47 if pattern == "tile" else 59))
        factor = 0.67 + tile_tone * 0.42 + n * 0.07 + fine * 0.035
        if local_y < 2:
            factor *= 0.49  # narrow shadow beneath the overlapping course
        elif local_y < 6:
            factor *= 0.91
        elif local_y > 27:
            factor *= 0.98
        if local_x < 2:
            factor *= 0.66
        elif local_x < 5:
            factor *= 1.035
        if pattern == "slate":
            factor *= 0.82

    return tuple(max(0.0, min(1.0, c * factor)) for c in base[:3])

def _attach_tiled_texture(material, pattern, base_color, seed, scale_hint=1.0):
    """Create a real packed, tileable image texture supported by glTF/GLB."""
    res = 256
    image_name = f"OW_BuildTex_{material.name}_{int(seed)}_{len(bpy.data.images):03d}"
    image = bpy.data.images.new(image_name, width=res, height=res, alpha=False, float_buffer=False)
    image.file_format = "PNG"
    try:
        image.colorspace_settings.name = "sRGB"
    except Exception:
        pass
    pixels = array("f", [0.0]) * (res * res * 4)
    base = tuple(float(c) for c in base_color[:3])
    for y in range(res):
        for x in range(res):
            rgb = _building_texture_pixel(pattern, x, y, res, seed, base)
            off = (y * res + x) * 4
            pixels[off:off + 4] = array("f", (*rgb, 1.0))
    image.pixels.foreach_set(pixels)
    image.update()
    try:
        image.pack()
    except Exception:
        pass

    material.use_nodes = True
    nt = material.node_tree
    nt.nodes.clear()
    output = nt.nodes.new("ShaderNodeOutputMaterial")
    output.location = (480, 0)
    principled = nt.nodes.new("ShaderNodeBsdfPrincipled")
    principled.location = (210, 0)
    principled.inputs["Roughness"].default_value = 0.86
    texcoord = nt.nodes.new("ShaderNodeTexCoord")
    texcoord.location = (-620, 0)
    texture = nt.nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.extension = "REPEAT"
    texture.interpolation = "Linear"
    texture.location = (-350, 0)
    nt.links.new(texcoord.outputs["UV"], texture.inputs["Vector"])
    nt.links.new(texture.outputs["Color"], principled.inputs["Base Color"])
    nt.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    for node in nt.nodes:
        node.select = False
    texture.select = True
    nt.nodes.active = texture
    material.diffuse_color = (*base, 1.0)
    material["ow_building_texture"] = image.name
    material["ow_texture_pattern"] = pattern
    return image

def _ensure_building_atlas(seed=0):
    """Atlas 2048² com os padrões das construções (células de 512px, 2x2 repetições).

    Reaproveita os mesmos padrões procedurais das texturas individuais, então o
    visual das casas não muda; muda só o número de materiais/primitivas no GLB.
    """
    cols, rows, cell = BUILDING_ATLAS_COLS, BUILDING_ATLAS_ROWS, BUILDING_ATLAS_CELL
    width, height = cols * cell, rows * cell
    tile = 256
    image_name = f"OW_BuildingAtlasTex_v13_{int(seed or 0)}"
    image = bpy.data.images.get(image_name)
    if image is None or image.size[0] != width or image.size[1] != height:
        if image is not None:
            bpy.data.images.remove(image)
        image = bpy.data.images.new(image_name, width=width, height=height,
                                    alpha=False, float_buffer=False)
        image.file_format = "JPEG"
        try:
            image.colorspace_settings.name = "sRGB"
        except Exception:
            pass
        pixels = array("f", [0.16, 0.13, 0.10, 1.0]) * (width * height)
        for index, name in enumerate(BUILDING_ATLAS_MATERIALS):
            col, row = index % cols, index // cols
            spec = BUILDING_TEXTURE_SPECS.get(name)
            base = BUILDING_TEXTURE_COLORS.get(name, EXTRA_MATERIALS.get(name, (0.5, 0.5, 0.5, 1)))
            base = tuple(float(c) for c in base[:3])
            # Um tile de padrão (256px), depois repetido 2x2 dentro da célula.
            tile_pixels = array("f", [0.0]) * (tile * tile * 4)
            if spec is not None:
                pattern = spec[0]
                for y in range(tile):
                    for x in range(tile):
                        rgb = _building_texture_pixel(pattern, x, y, tile,
                                                      int(seed or 0) + index * 101, base)
                        off = (y * tile + x) * 4
                        tile_pixels[off:off + 4] = array("f", (*rgb, 1.0))
            else:
                for k in range(tile * tile):
                    tile_pixels[k * 4:k * 4 + 4] = array("f", (*base, 1.0))
            for cy in range(cell):
                src_row = (cy % tile) * tile * 4
                row_pixels = tile_pixels[src_row:src_row + tile * 4] * (cell // tile)
                dest = ((row * cell + cy) * width + col * cell) * 4
                pixels[dest:dest + cell * 4] = row_pixels
        image.pixels.foreach_set(pixels)
        image.update()
        try:
            image.pack()
        except Exception:
            pass
        image.use_fake_user = True

    material = bpy.data.materials.get(BUILDING_ATLAS_NAME)
    if material is None:
        material = bpy.data.materials.new(BUILDING_ATLAS_NAME)
    material.use_nodes = True
    nt = material.node_tree
    nt.nodes.clear()
    output = nt.nodes.new("ShaderNodeOutputMaterial")
    output.location = (480, 0)
    principled = nt.nodes.new("ShaderNodeBsdfPrincipled")
    principled.location = (210, 0)
    principled.inputs["Roughness"].default_value = 0.86
    texcoord = nt.nodes.new("ShaderNodeTexCoord")
    texcoord.location = (-620, 0)
    texture = nt.nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.extension = "CLIP"
    texture.interpolation = "Linear"
    texture.location = (-350, 0)
    nt.links.new(texcoord.outputs["UV"], texture.inputs["Vector"])
    nt.links.new(texture.outputs["Color"], principled.inputs["Base Color"])
    nt.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    for node in nt.nodes:
        node.select = False
    texture.select = True
    nt.nodes.active = texture
    material.diffuse_color = (0.62, 0.52, 0.40, 1.0)
    material["ow_building_atlas"] = image.name
    return material

def assign_projected_uvs(obj, material_scales=None, layer_name="SurfaceUV", atlas_cells=None):
    """Assign consistent, scale-correct UVs projected onto each polygon's true plane.

    Walls use horizontal U and vertical V. Sloped roofs use the projected ridge axis and
    its in-plane perpendicular, avoiding the flattened/stretched roofs caused by dropping
    one world axis based only on the polygon's dominant normal component.
    """
    if obj is None or obj.type != "MESH" or not obj.data.polygons:
        return
    scales = material_scales or {}
    mesh = obj.data
    uv = mesh.uv_layers.get(layer_name) or mesh.uv_layers.new(name=layer_name)
    axis_x = Vector((1.0, 0.0, 0.0))
    axis_y = Vector((0.0, 1.0, 0.0))
    axis_z = Vector((0.0, 0.0, 1.0))

    for poly in mesh.polygons:
        normal = poly.normal.copy()
        if normal.length_squared < 1e-12:
            normal = axis_z.copy()
        else:
            normal.normalize()

        if abs(normal.z) < 0.30:
            # Vertical surfaces: horizontal direction around the building + world up.
            tangent = axis_z.cross(normal)
            if tangent.length_squared < 1e-10:
                tangent = axis_x.copy()
            else:
                tangent.normalize()
            bitangent = normal.cross(tangent)
            if bitangent.length_squared < 1e-10:
                bitangent = axis_z.copy()
            else:
                bitangent.normalize()
            if bitangent.dot(axis_z) < 0.0:
                tangent.negate()
                bitangent.negate()
        else:
            # Sloped/horizontal faces: project the horizontal world axis that lies most
            # in the plane. On gabled roofs this follows the ridge rather than collapsing
            # the slope into XY/XZ and producing stretched or disconnected shingles.
            candidates = []
            for axis in (axis_x, axis_y):
                projected = axis - normal * axis.dot(normal)
                candidates.append(projected)
            tangent = max(candidates, key=lambda v: v.length_squared)
            if tangent.length_squared < 1e-10:
                tangent = axis_x.copy()
            tangent.normalize()
            bitangent = normal.cross(tangent)
            if bitangent.length_squared < 1e-10:
                bitangent = axis_y.copy()
            else:
                bitangent.normalize()
            if bitangent.dot(axis_z) < 0.0:
                # Keep the vertical/in-slope texture direction consistent across opposing
                # roof faces; horizontal mirroring is less noticeable than flipped courses.
                bitangent.negate()

        scale = max(0.25, float(scales.get(poly.material_index, 4.0)))
        raw = []
        for loop_index in poly.loop_indices:
            co = mesh.vertices[mesh.loops[loop_index].vertex_index].co
            raw.append((loop_index, co.dot(tangent) / scale, co.dot(bitangent) / scale))
        cell = (atlas_cells or {}).get(poly.material_index)
        if cell is None:
            for loop_index, u, v in raw:
                uv.data[loop_index].uv = (u, v)
        else:
            # v0.13: remapeia a face para dentro da célula do atlas. A fase do
            # padrão recomeça na borda da face (a emenda já existia no canto da
            # caixa) e faces maiores que as repetições da célula são levemente
            # comprimidas em vez de vazar para a célula vizinha.
            min_u = min(u for _, u, _ in raw)
            min_v = min(v for _, _, v in raw)
            range_u = max(u for _, u, _ in raw) - min_u
            range_v = max(v for _, _, v in raw) - min_v
            repeats = BUILDING_ATLAS_REPEATS
            shrink = min(1.0, (repeats - 0.04) / max(range_u, range_v, 1e-6))
            col, row = cell
            for loop_index, u, v in raw:
                frac_u = 0.01 + 0.98 * ((u - min_u) * shrink) / repeats
                frac_v = 0.01 + 0.98 * ((v - min_v) * shrink) / repeats
                uv.data[loop_index].uv = ((col + frac_u) / BUILDING_ATLAS_COLS,
                                          (row + frac_v) / BUILDING_ATLAS_ROWS)

    uv.active_render = True
    mesh.uv_layers.active = uv

def _biome_average_colors():
    """Average existing biome swatches for a seamless terrain albedo texture."""
    result = {}
    for biome, variants in BIOME_VARIANTS.items():
        count = max(1, len(variants))
        result[biome] = tuple(
            sum(color[channel] for _, color in variants) / count
            for channel in range(3)
        )
    return result

def effective_river_channel_radius(settings, spacing):
    """Approximate outer half-width of v0.5 channels for shoreline tinting."""
    return max(float(settings.river_width) * 1.65, float(spacing) * 3.25)


def create_terrain_albedo_texture(biomes, road_paths, river_paths, settings, half, climate=None, slopes=None, plaza_centers=None):
    """Bake biome colors, rivers and roads into OW_Terrain albedo texture."""
    n = len(biomes)
    resolution = int(clamp(getattr(settings, "road_texture_resolution", 2048), 512, 4096))
    world_size = max(float(settings.world_size), 1.0)
    palette = _biome_average_colors()
    biome_rgb = _surface_grid_colors(biomes, slopes, climate, settings, palette)

    # Image names are unique per generation so a failed rebuild cannot mutate the
    # packed texture still referenced by the last successfully generated world.
    image_name = f"OW_TerrainAlbedo_{settings.seed}_{len(bpy.data.images):03d}"
    image = bpy.data.images.new(image_name, width=resolution, height=resolution, alpha=False, float_buffer=False)
    # v0.13: JPEG (sem alfa) — o PNG do terreno era ~6 MB do GLB.
    image.file_format = "JPEG"
    try:
        image.colorspace_settings.name = "sRGB"
    except Exception:
        pass

    pixel_count = resolution * resolution
    tone_tab = _random_table(64, int(settings.seed) + 11)
    grain_tab = _random_table(256, int(settings.seed) + 23)
    pixels = array("f", [0.0]) * (pixel_count * 4)
    # One packed image is more reliable in glTF/Godot than a shader graph
    # mixing separate biome materials, water meshes or external road geometry.
    for py in range(resolution):
        gy = (py / (resolution - 1)) * (n - 1)
        j0 = int(gy)
        j1 = min(n - 1, j0 + 1)
        ty = gy - j0
        for px in range(resolution):
            gx = (px / (resolution - 1)) * (n - 1)
            i0 = int(gx)
            i1 = min(n - 1, i0 + 1)
            tx = gx - i0
            c00 = biome_rgb[i0][j0]
            c10 = biome_rgb[i1][j0]
            c01 = biome_rgb[i0][j1]
            c11 = biome_rgb[i1][j1]
            offset = (py * resolution + px) * 4
            # Bilinear blending keeps biome boundaries from looking like tiled patches.
            noise_value = (_table_sample(tone_tab, 64, px / 40.0, py / 40.0) - 0.5) * 0.045 + (_table_sample(grain_tab, 256, px / 3.0, py / 3.0) - 0.5) * 0.02
            for channel in range(3):
                a = c00[channel] * (1.0 - tx) + c10[channel] * tx
                b = c01[channel] * (1.0 - tx) + c11[channel] * tx
                value = clamp(a * (1.0 - ty) + b * ty + noise_value, 0.0, 1.0)
                pixels[offset + channel] = value
            pixels[offset + 3] = 1.0

    # Paint river channels directly into the same terrain albedo. The actual terrain
    # heights were carved earlier by carve_rivers(), so the riverbed texture follows the
    # recessed bed and has no independent mesh or collider to float above the ground.
    river_mask = bytearray(pixel_count)
    bank_mask = bytearray(pixel_count)
    if river_paths:
        pixels_per_unit = (resolution - 1) / world_size
        grid_spacing = world_size / max(1, n - 1)
        visible_width = max(float(settings.river_width), grid_spacing * 0.65)
        water_radius = max(1.0, visible_width * 0.5 * pixels_per_unit)
        channel_radius = effective_river_channel_radius(settings, grid_spacing) * pixels_per_unit
        # Keep the tint inside the carved banks. A muted damp-soil tint softens
        # the shoreline; the central water is more opaque but still gets subtle grain.
        bank_outer = max(channel_radius, water_radius + 1.0)
        margin = int(math.ceil(bank_outer))
        for path in river_paths:
            if len(path) < 2:
                continue
            # v0.5 supplies centerline samples directly in world-space XY:
            # each point is [x, y], rather than the older terrain-grid [i, j] indices.
            mapped = [
                ((float(point[0]) + half) / world_size * (resolution - 1),
                 (float(point[1]) + half) / world_size * (resolution - 1))
                for point in path
            ]
            for (ax, ay), (bx, by) in zip(mapped[:-1], mapped[1:]):
                dx, dy = bx - ax, by - ay
                denom = dx * dx + dy * dy
                if denom < 1e-8:
                    continue
                min_x = max(0, int(math.floor(min(ax, bx) - margin)))
                max_x = min(resolution - 1, int(math.ceil(max(ax, bx) + margin)))
                min_y = max(0, int(math.floor(min(ay, by) - margin)))
                max_y = min(resolution - 1, int(math.ceil(max(ay, by) + margin)))
                for py in range(min_y, max_y + 1):
                    for px in range(min_x, max_x + 1):
                        t = clamp(((px - ax) * dx + (py - ay) * dy) / denom, 0.0, 1.0)
                        qx, qy = ax + t * dx, ay + t * dy
                        distance = math.hypot(px - qx, py - qy)
                        idx = py * resolution + px
                        if distance <= water_radius:
                            # Slightly vary opacity near the edge to avoid a ruler-sharp stripe.
                            edge = distance / max(water_radius, 1.0)
                            water_alpha = 0.86 + 0.14 * (1.0 - smoothstep01((edge - 0.82) / 0.18))
                            v = int(clamp(water_alpha, 0.0, 1.0) * 255.0)
                            if v > river_mask[idx]:
                                river_mask[idx] = v
                        elif distance < bank_outer:
                            fade = 1.0 - smoothstep01(
                                (distance - water_radius) / max(bank_outer - water_radius, 1.0)
                            )
                            v = int(clamp(0.34 * fade, 0.0, 1.0) * 255.0)
                            if v > bank_mask[idx]:
                                bank_mask[idx] = v

        wet_bank = (0.24, 0.29, 0.19)
        # Texture-only change: the river channel is baked as wet silt / pebbly riverbed
        # instead of blue paint. Geometry, carving and masks are unchanged.
        water = RIVERBED_COLOR
        for idx, mask_value in enumerate(bank_mask):
            if not mask_value:
                continue
            alpha = (mask_value / 255.0) * 0.72
            offset = idx * 4
            for channel in range(3):
                pixels[offset + channel] = pixels[offset + channel] * (1.0 - alpha) + wet_bank[channel] * alpha
        for idx, mask_value in enumerate(river_mask):
            if not mask_value:
                continue
            alpha = mask_value / 255.0
            offset = idx * 4
            # Deterministic low-amplitude variation gives the painted water a little texture.
            grain_key = (idx * 1664525 + int(settings.seed) * 1013904223) & 0xFFFFFFFF
            grain = ((grain_key & 255) / 255.0 - 0.5) * 0.035
            # Sparse darker/lighter pebble speckles break up the flat silt colour.
            pebble_key = ((grain_key >> 8) * 2654435761) & 0xFFFFFFFF
            pebble = (pebble_key >> 24) / 255.0
            if pebble > 0.93:
                grain += 0.05
            elif pebble < 0.07:
                grain -= 0.045
            for channel in range(3):
                water_value = clamp(water[channel] + grain, 0.0, 1.0)
                pixels[offset + channel] = pixels[offset + channel] * (1.0 - alpha) + water_value * alpha

    # v0.13: praça de pedra no centro de cada assentamento, pintada antes das
    # ruas para elas desembocarem nela.
    if plaza_centers:
        pixels_per_unit = (resolution - 1) / world_size
        plaza_radius = 10.0 * pixels_per_unit
        margin = int(math.ceil(plaza_radius))
        stone = (0.45, 0.43, 0.38)
        for cx, cy in plaza_centers:
            pcx = (cx + half) / world_size * (resolution - 1)
            pcy = (cy + half) / world_size * (resolution - 1)
            for py in range(max(0, int(pcy - margin)), min(resolution, int(pcy + margin + 1))):
                for px in range(max(0, int(pcx - margin)), min(resolution, int(pcx + margin + 1))):
                    distance = math.hypot(px - pcx, py - pcy)
                    if distance > plaza_radius:
                        continue
                    alpha = 0.92 * (1.0 - smoothstep01((distance / plaza_radius - 0.82) / 0.18))
                    offset = (py * resolution + px) * 4
                    grain_key = ((py * resolution + px) * 1103515245 + int(settings.seed) * 12345) & 0x7fffffff
                    grain = ((grain_key & 1023) / 1023.0 - 0.5) * 0.05
                    for channel in range(3):
                        value = clamp(stone[channel] + grain, 0.0, 1.0)
                        pixels[offset + channel] = pixels[offset + channel] * (1.0 - alpha) + value * alpha

    # A compact byte mask keeps rasterization memory use low even at 4096².
    road_mask = bytearray(pixel_count)
    if road_paths:
        pixels_per_unit = (resolution - 1) / world_size
        # v0.13: cada caminho traz a própria largura (estrada larga, rua interna
        # estreita); itens antigos só com pontos usam a largura da estrada.
        for entry in road_paths:
            if isinstance(entry, tuple):
                path, path_width = entry
            else:
                path, path_width = entry, float(settings.road_width)
            if len(path) < 2:
                continue
            core_radius = max(0.75, float(path_width) * pixels_per_unit * 0.42)
            outer_radius = max(core_radius + 1.0, float(path_width) * pixels_per_unit * 0.78)
            outer_sq = outer_radius * outer_radius
            margin = int(math.ceil(outer_radius))
            mapped = [
                ((x + half) / world_size * (resolution - 1),
                 (y + half) / world_size * (resolution - 1))
                for x, y in path
            ]
            for (ax, ay), (bx, by) in zip(mapped[:-1], mapped[1:]):
                dx, dy = bx - ax, by - ay
                denom = dx * dx + dy * dy
                if denom < 1e-8:
                    continue
                min_x = max(0, int(math.floor(min(ax, bx) - margin)))
                max_x = min(resolution - 1, int(math.ceil(max(ax, bx) + margin)))
                min_y = max(0, int(math.floor(min(ay, by) - margin)))
                max_y = min(resolution - 1, int(math.ceil(max(ay, by) + margin)))
                for py in range(min_y, max_y + 1):
                    for px in range(min_x, max_x + 1):
                        t = clamp(((px - ax) * dx + (py - ay) * dy) / denom, 0.0, 1.0)
                        qx, qy = ax + t * dx, ay + t * dy
                        d2 = (px - qx) ** 2 + (py - qy) ** 2
                        if d2 > outer_sq:
                            continue
                        distance = math.sqrt(d2)
                        if distance <= core_radius:
                            alpha = 0.94
                        else:
                            edge_t = (distance - core_radius) / max(outer_radius - core_radius, 0.001)
                            alpha = 0.94 * (1.0 - smoothstep01(edge_t))
                        idx = py * resolution + px
                        mask_value = int(clamp(alpha, 0.0, 1.0) * 255.0)
                        if mask_value > road_mask[idx]:
                            road_mask[idx] = mask_value

        dirt = EXTRA_MATERIALS["OW_RoadDirt"][:3]
        for idx, mask_value in enumerate(road_mask):
            if not mask_value:
                continue
            alpha = (mask_value / 255.0) * 0.96
            offset = idx * 4
            # Mild deterministic dirt grain; no displacement or surface thickness.
            grain_key = (idx * 1103515245 + int(settings.seed) * 12345) & 0x7fffffff
            grain = ((grain_key & 1023) / 1023.0 - 0.5) * 0.035
            for channel in range(3):
                dirt_value = clamp(dirt[channel] + grain, 0.0, 1.0)
                pixels[offset + channel] = pixels[offset + channel] * (1.0 - alpha) + dirt_value * alpha

    image.pixels.foreach_set(pixels)
    image.update()
    image.pack()
    image.use_fake_user = True
    return image

def create_terrain_surface_material(image, seed):
    """A simple Principled + image-texture material exports cleanly to glTF/Godot."""
    material_name = f"OW_TerrainSurface_{seed}_{len(bpy.data.materials):03d}"
    material = bpy.data.materials.new(material_name)
    material.use_nodes = True
    material.diffuse_color = (0.30, 0.40, 0.22, 1.0)
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (520, 40)
    principled = nodes.new("ShaderNodeBsdfPrincipled")
    principled.location = (260, 40)
    principled.inputs["Roughness"].default_value = 0.92
    uv_node = nodes.new("ShaderNodeUVMap")
    uv_node.uv_map = "OverworldUV"
    uv_node.location = (-520, 40)
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.interpolation = "Linear"
    texture.extension = "EXTEND"
    texture.location = (-260, 40)
    links.new(uv_node.outputs["UV"], texture.inputs["Vector"])
    links.new(texture.outputs["Color"], principled.inputs["Base Color"])
    links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    # Mark the real image node active as well as connected. This improves compatibility
    # with export/import tools that inspect the active Image Texture node.
    for node in nodes:
        node.select = False
    texture.select = True
    nodes.active = texture
    return material


# -----------------------------------------------------------------------------
# World props, vegetation, settlements and points of interest

def create_child_collection(parent, name):
    col = bpy.data.collections.new(name)
    parent.children.link(col)
    return col


def iter_collection_tree(col):
    yield col
    for child in col.children:
        yield from iter_collection_tree(child)


def remove_collection_tree(col):
    for child in list(col.children):
        remove_collection_tree(child)
    for obj in list(col.objects):
        data = obj.data if obj.type == "MESH" else None
        bpy.data.objects.remove(obj, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)
    bpy.data.collections.remove(col, do_unlink=True)


def make_object(name, verts, faces, collection, material_names, material_indices=None, smooth=False):
    if not verts or not faces:
        return None
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(verts, [], faces)
    for mat_name in material_names:
        mat = bpy.data.materials.get(mat_name)
        if mat is not None:
            mesh.materials.append(mat)
    count = len(mesh.polygons)
    if count:
        if material_indices is not None:
            max_index = max(0, len(mesh.materials) - 1)
            mats = [min(max(int(m), 0), max_index) for m in material_indices[:count]]
            if len(mats) < count:
                mats.extend([0] * (count - len(mats)))
            mesh.polygons.foreach_set("material_index", mats)
        mesh.polygons.foreach_set("use_smooth", [bool(smooth)] * count)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def assign_vertex_uvs(obj, vert_uvs, name="WorldUV"):
    """Assigns per-vertex UVs (continuous, no seams) to every loop."""
    if obj is None or not vert_uvs:
        return
    mesh = obj.data
    layer = mesh.uv_layers.new(name=name)
    if layer is None:
        return
    loop_count = len(mesh.loops)
    vertex_indices = [0] * loop_count
    mesh.loops.foreach_get("vertex_index", vertex_indices)
    flat = [0.0] * (loop_count * 2)
    for k, vi in enumerate(vertex_indices):
        u, v = vert_uvs[vi]
        flat[2 * k] = u
        flat[2 * k + 1] = v
    layer.data.foreach_set("uv", flat)


def add_box_geometry(verts, faces, material_indices, cx, cy, z0, width, depth, height, mat_index=0):
    x0, x1 = cx - width * 0.5, cx + width * 0.5
    y0, y1 = cy - depth * 0.5, cy + depth * 0.5
    z1 = z0 + height
    start = len(verts)
    verts.extend([
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    ])
    faces.extend([
        (start + 0, start + 3, start + 2, start + 1),
        (start + 4, start + 5, start + 6, start + 7),
        (start + 0, start + 1, start + 5, start + 4),
        (start + 1, start + 2, start + 6, start + 5),
        (start + 2, start + 3, start + 7, start + 6),
        (start + 3, start + 0, start + 4, start + 7),
    ])
    material_indices.extend([mat_index] * 6)


def add_plane_geometry(verts, faces, material_indices, cx, cy, z0, width, height,
                       facing, mat_index=0):
    """Quad vertical único (janela, vidro, lanterna) em vez de caixa completa.

    facing: "-y" frente, "+y" fundo, "-x" esquerda, "+x" direita. A normal
    aponta para fora da parede; z0 é a base do quad.
    """
    hw = width * 0.5
    if facing == "-y":
        corners = [(cx - hw, cy, z0), (cx + hw, cy, z0),
                   (cx + hw, cy, z0 + height), (cx - hw, cy, z0 + height)]
    elif facing == "+y":
        corners = [(cx + hw, cy, z0), (cx - hw, cy, z0),
                   (cx - hw, cy, z0 + height), (cx + hw, cy, z0 + height)]
    elif facing == "-x":
        corners = [(cx, cy + hw, z0), (cx, cy - hw, z0),
                   (cx, cy - hw, z0 + height), (cx, cy + hw, z0 + height)]
    else:  # "+x"
        corners = [(cx, cy - hw, z0), (cx, cy + hw, z0),
                   (cx, cy + hw, z0 + height), (cx, cy - hw, z0 + height)]
    start = len(verts)
    verts.extend(corners)
    faces.append((start, start + 1, start + 2, start + 3))
    material_indices.append(mat_index)


def add_cone_geometry(verts, faces, material_indices, cx, cy, z0, radius1, radius2, height,
                      segments=6, mat_index=0, rotation=0.0):
    if height <= 0 or segments < 3:
        return
    start = len(verts)
    for k in range(segments):
        a = rotation + math.tau * k / segments
        verts.append((cx + math.cos(a) * radius1, cy + math.sin(a) * radius1, z0))
    if radius2 > 1e-5:
        for k in range(segments):
            a = rotation + math.tau * k / segments
            verts.append((cx + math.cos(a) * radius2, cy + math.sin(a) * radius2, z0 + height))
        for k in range(segments):
            kn = (k + 1) % segments
            faces.append((start + k, start + kn, start + segments + kn, start + segments + k))
            material_indices.append(mat_index)
        top_center = len(verts)
        verts.append((cx, cy, z0 + height))
        for k in range(segments):
            kn = (k + 1) % segments
            faces.append((start + segments + k, start + segments + kn, top_center))
            material_indices.append(mat_index)
    else:
        apex = len(verts)
        verts.append((cx, cy, z0 + height))
        for k in range(segments):
            kn = (k + 1) % segments
            faces.append((start + k, start + kn, apex))
            material_indices.append(mat_index)
    bottom_center = len(verts)
    verts.append((cx, cy, z0))
    for k in range(segments):
        kn = (k + 1) % segments
        faces.append((start + kn, start + k, bottom_center))
        material_indices.append(mat_index)


def add_ico_geometry(verts, faces, material_indices, cx, cy, cz, rx, ry, rz, mat_index=0):
    start = len(verts)
    verts.extend([
        (cx, cy, cz + rz), (cx, cy, cz - rz),
        (cx + rx, cy, cz), (cx - rx, cy, cz),
        (cx, cy + ry, cz), (cx, cy - ry, cz),
    ])
    tris = [
        (0, 2, 4), (0, 4, 3), (0, 3, 5), (0, 5, 2),
        (1, 4, 2), (1, 3, 4), (1, 5, 3), (1, 2, 5),
    ]
    for tri in tris:
        faces.append(tuple(start + x for x in tri))
        material_indices.append(mat_index)


def sample_grid(grid, x, y, half_size, spacing):
    """Bilinear sample (used for scalar fields such as moisture)."""
    n = len(grid)
    gx = clamp((x + half_size) / spacing, 0.0, n - 1.000001)
    gy = clamp((y + half_size) / spacing, 0.0, n - 1.000001)
    i0, j0 = int(gx), int(gy)
    i1, j1 = min(i0 + 1, n - 1), min(j0 + 1, n - 1)
    tx, ty = gx - i0, gy - j0
    a = grid[i0][j0] * (1.0 - tx) + grid[i1][j0] * tx
    b = grid[i0][j1] * (1.0 - tx) + grid[i1][j1] * tx
    return a * (1.0 - ty) + b * ty


def sample_terrain(heights, x, y, half_size, spacing):
    """Exact height on the triangulated OW_Terrain surface (same diagonal pattern
    as the mesh), so roads, props and markers touch the visible ground."""
    n = len(heights)
    gx = clamp((x + half_size) / spacing, 0.0, n - 1.000001)
    gy = clamp((y + half_size) / spacing, 0.0, n - 1.000001)
    i, j = int(gx), int(gy)
    tx, ty = gx - i, gy - j
    h00 = heights[i][j]
    h10 = heights[i + 1][j]
    h01 = heights[i][j + 1]
    h11 = heights[i + 1][j + 1]
    if (i + j) % 2 == 0:
        if tx >= ty:
            return h00 + (h10 - h00) * tx + (h11 - h10) * ty
        return h00 + (h11 - h01) * tx + (h01 - h00) * ty
    if tx + ty <= 1.0:
        return h00 + (h10 - h00) * tx + (h01 - h00) * ty
    return h11 + (h01 - h11) * (1.0 - tx) + (h10 - h11) * (1.0 - ty)


def nearest_cell(x, y, half_size, spacing, n):
    i = int(round(clamp((x + half_size) / spacing, 0, n - 1)))
    j = int(round(clamp((y + half_size) / spacing, 0, n - 1)))
    return i, j


def slope_at(heights, i, j, spacing):
    n = len(heights)
    il, ir = max(0, i - 1), min(n - 1, i + 1)
    jd, ju = max(0, j - 1), min(n - 1, j + 1)
    dx = (heights[ir][j] - heights[il][j]) / (max(1, ir - il) * spacing)
    dy = (heights[i][ju] - heights[i][jd]) / (max(1, ju - jd) * spacing)
    return math.sqrt(dx * dx + dy * dy)


def distance_point_segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = clamp(((px - ax) * dx + (py - ay) * dy) / denom, 0.0, 1.0)
    qx, qy = ax + t * dx, ay + t * dy
    return math.hypot(px - qx, py - qy)


def chaikin(points, iterations=2):
    """Corner-cutting smoothing; keeps endpoints. Works on tuples of any length."""
    pts = list(points)
    for _ in range(iterations):
        if len(pts) < 3:
            break
        out = [pts[0]]
        for a, b in zip(pts[:-1], pts[1:]):
            out.append(tuple(a[k] * 0.75 + b[k] * 0.25 for k in range(len(a))))
            out.append(tuple(a[k] * 0.25 + b[k] * 0.75 for k in range(len(a))))
        out.append(pts[-1])
        pts = out
    return pts


def resample_polyline(points, step):
    """Uniform resampling along xy arc length; extra tuple components are interpolated."""
    if len(points) < 2 or step <= 0:
        return list(points)
    out = [points[0]]
    carry = 0.0
    for a, b in zip(points[:-1], points[1:]):
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if seg < 1e-9:
            continue
        d = step - carry
        while d <= seg:
            t = d / seg
            out.append(tuple(a[k] + (b[k] - a[k]) * t for k in range(len(a))))
            d += step
        carry = seg - (d - step)
    last = points[-1]
    if math.hypot(out[-1][0] - last[0], out[-1][1] - last[1]) > step * 0.3:
        out.append(last)
    elif len(out) > 1:
        out[-1] = last
    return out


def polyline_length(points):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points[:-1], points[1:]))


def region_name(x, y, half):
    r = math.hypot(x, y) / max(half, 1e-6)
    if r < 0.22:
        return "central"
    names = ["east", "north-east", "north", "north-west", "west", "south-west", "south", "south-east"]
    angle = math.atan2(y, x)
    return names[int(round(angle / (math.pi / 4.0))) % 8]


class PointHash:
    """Tiny spatial hash for proximity tests (roads, POI spacing)."""

    def __init__(self, cell):
        self.cell = max(1e-3, cell)
        self.buckets = {}

    def add(self, x, y, payload=None):
        key = (int(math.floor(x / self.cell)), int(math.floor(y / self.cell)))
        self.buckets.setdefault(key, []).append((x, y, payload))

    def near(self, x, y, radius):
        cx, cy = int(math.floor(x / self.cell)), int(math.floor(y / self.cell))
        reach = int(math.ceil(radius / self.cell))
        r2 = radius * radius
        for bx in range(cx - reach, cx + reach + 1):
            for by in range(cy - reach, cy + reach + 1):
                for px, py, _ in self.buckets.get((bx, by), ()):
                    if (px - x) ** 2 + (py - y) ** 2 < r2:
                        return True
        return False


# -----------------------------------------------------------------------------
# World geography and climate


def generate_heightfield(settings, rng):
    n = settings.terrain_resolution
    if n % 2 == 0:
        n = min(513, n + 1)
    ws = settings.world_size
    half = ws * 0.5
    spacing = ws / (n - 1)
    ox, oy = rng.uniform(-700.0, 700.0), rng.uniform(-700.0, 700.0)
    oz = (settings.seed % 100003) * 0.017 + 0.31
    warp = getattr(settings, "domain_warp", 0.5)
    irr = getattr(settings, "coast_irregularity", 0.55)

    # Alguns "núcleos continentais" deslocados quebram a simetria de ilha circular.
    blobs = []
    for _ in range(rng.randint(2, 4)):
        blobs.append((rng.uniform(-0.48, 0.48), rng.uniform(-0.48, 0.48),
                      rng.uniform(0.32, 0.62), rng.uniform(0.25, 0.55)))

    heights = [[0.0] * n for _ in range(n)]
    moisture = [[0.5] * n for _ in range(n)]
    temp_noise = [[0.0] * n for _ in range(n)]

    land_scale = max(30.0, settings.terrain_height * 2.2)
    th = settings.terrain_height
    mh = settings.mountain_height
    for i in range(n):
        x = -half + i * spacing
        nx = x / half
        hrow, mrow, trow = heights[i], moisture[i], temp_noise[i]
        for j in range(n):
            y = -half + j * spacing
            ny = y / half
            # Domain warping: coordenadas distorcidas geram baías, penínsulas e cadeias curvas.
            wnx = nx + fractal2d(x, y, ws * 0.30, ox + 21.3, oy - 7.7, oz + 9.1, 3) * warp * 0.35
            wny = ny + fractal2d(x, y, ws * 0.30, ox - 15.2, oy + 13.4, oz + 9.9, 3) * warp * 0.35
            wx, wy = wnx * half, wny * half

            radial = math.sqrt((wnx * 0.95) ** 2 + (wny * 1.08) ** 2)
            blob = 0.0
            for bx, by, br, bs in blobs:
                d = math.hypot(wnx - bx, wny - by) / br
                if d < 1.0:
                    blob = max(blob, bs * (1.0 - d * d) ** 2)
            coast_noise = fractal2d(wx, wy, ws * 0.23, ox, oy, oz + 1.2, 4)
            shape = 1.0 - radial * (1.0 - 0.25 * irr) + blob * irr + coast_noise * (0.12 + 0.38 * irr)
            continental = shape * land_scale
            land_mask = smoothstep01(shape * 3.0)

            macro = fractal2d(wx, wy, ws * 0.19, ox + 3.1, oy - 4.7, oz + 2.4, 4)
            detail = fractal2d(wx, wy, ws * 0.065, ox - 8.1, oy + 2.2, oz + 3.3, 3)
            valley_n = fractal2d(wx, wy, ws * 0.16, ox + 6.6, oy + 1.9, oz + 6.3, 3)
            valley = (1.0 - smoothstep01(abs(valley_n) / 0.28)) * th * 0.55 * land_mask

            mountain_place = fractal2d(wx, wy, ws * 0.31, ox + 11.4, oy + 6.2, oz + 4.1, 3)
            zone = smoothstep01((mountain_place + 0.05) * 1.6)
            ridge = ridged2d(wx, wy, ws * 0.13, ox - 2.5, oy - 9.2, oz + 5.5, 3)
            ridge = smoothstep01((ridge - 0.30) / 0.60)
            mountain = zone * ridge * mh * land_mask

            micro = fractal2d(wx, wy, ws * 0.035, ox + 17.0, oy - 5.5, oz + 11.0, 4)
            raw_height = continental + macro * th * 0.72 + detail * th * 0.30 - valley + mountain + micro * th * 0.10 * land_mask

            # Bordas submersas: o mapa não termina abruptamente num penhasco quadrado.
            edge = math.hypot(nx, ny)
            edge_fade = smoothstep01((1.0 - edge) / 0.23)
            hrow[j] = raw_height * edge_fade + (-SEA_FLOOR_DEPTH) * (1.0 - edge_fade)

            wet_noise = fractal2d(x, y, ws * 0.21, ox + 5.8, oy - 12.0, oz + 7.1, 3)
            mrow[j] = clamp(
                0.52 + wet_noise * 0.24
                + 0.10 * math.sin(x / ws * 7.0 + y / ws * 3.5 + settings.seed * 0.13)
                + 0.07 * math.cos(y / ws * 8.0 - x / ws * 2.5),
                0.0, 1.0,
            )
            trow[j] = fractal2d(x, y, ws * 0.34, ox - 13.0, oy + 2.7, oz + 8.2, 3)
    return n, half, spacing, heights, moisture, temp_noise


def relax_heightfield(heights, settings, half, spacing):
    """Laplacian relaxation that removes faceting while preserving peaks and the coastline.

    - Lowering (peaks/ridges) is damped by `peak_preservation`.
    - Cells never cross the sea level, so coastlines stay put.
    - The submerged border band is left untouched.
    """
    iterations = int(getattr(settings, "smoothing_iterations", 2))
    strength = float(getattr(settings, "smoothing_strength", 0.5))
    preserve = float(getattr(settings, "peak_preservation", 0.7))
    if iterations <= 0 or strength <= 0.0:
        return
    n = len(heights)
    sl = settings.sea_level
    border = int(math.ceil(0.23 * half / spacing))
    lo, hi = max(1, border), min(n - 2, n - 1 - border)
    if lo > hi:
        return
    down_factor = 1.0 - clamp(preserve, 0.0, 1.0)
    for _ in range(iterations):
        src = [row[:] for row in heights]
        for i in range(lo, hi + 1):
            r0, r1, r2 = src[i - 1], src[i], src[i + 1]
            out = heights[i]
            for j in range(lo, hi + 1):
                h = r1[j]
                avg = ((r0[j] + r2[j] + r1[j - 1] + r1[j + 1]) * 0.125
                       + (r0[j - 1] + r0[j + 1] + r2[j - 1] + r2[j + 1]) * 0.0625
                       + h * 0.25)
                d = (avg - h) * strength
                if d < 0.0:
                    d *= down_factor
                nh = h + d
                if (h - sl) * (nh - sl) < 0.0:
                    continue
                out[j] = nh


# -----------------------------------------------------------------------------
# Hydrology


def compute_drainage(flat, n, sea_level):
    """Priority-flood (Barnes et al.) from the ocean/border.

    Returns D8 downstream index per cell (-1 for outlets) and flow accumulation.
    Depressions are implicitly filled so every land cell drains to the sea.
    O(N log N) time, O(N) memory.
    """
    count = n * n
    down = [-1] * count
    visited = bytearray(count)
    heap = []
    for idx in range(count):
        i, j = divmod(idx, n)
        if i == 0 or j == 0 or i == n - 1 or j == n - 1 or flat[idx] <= sea_level:
            visited[idx] = 1
            heap.append((flat[idx], idx))
    heapq.heapify(heap)
    order = []
    pop, push = heapq.heappop, heapq.heappush
    while heap:
        h, c = pop(heap)
        order.append(c)
        i, j = divmod(c, n)
        for di, dj, _ in NEIGHBORS8:
            ni, nj = i + di, j + dj
            if 0 <= ni < n and 0 <= nj < n:
                k = ni * n + nj
                if not visited[k]:
                    visited[k] = 1
                    down[k] = c
                    hk = flat[k]
                    push(heap, (hk if hk > h else h, k))
    acc = [1] * count
    for c in reversed(order):
        d = down[c]
        if d >= 0:
            acc[d] += acc[c]
    return down, acc


def generate_river_network(heights, settings, rng, half, spacing):
    count = settings.river_count if settings.generate_rivers else 0
    if count <= 0:
        return []
    n = len(heights)
    sl = settings.sea_level
    ws = settings.world_size
    flat = [h for row in heights for h in row]
    land = [h for h in flat if h > sl]
    if not land:
        return []
    down, acc = compute_drainage(flat, n, sl)
    max_land_acc = max((acc[k] for k in range(n * n) if flat[k] > sl), default=2)
    log_max = math.log(max(2, max_land_acc))

    max_h = max(land)
    threshold = min(max(sl + 18.0, settings.terrain_height * 0.85), sl + (max_h - sl) * 0.55)
    candidates = []
    for i in range(3, n - 3, 2):
        row = heights[i]
        for j in range(3, n - 3, 2):
            h = row[j]
            if h > threshold:
                candidates.append((h + rng.uniform(-2.0, 2.0), i, j))
    candidates.sort(reverse=True)
    pool = candidates[:max(count * 40, 120)]
    rng.shuffle(pool)

    min_start = ws * 0.085
    starts = []
    occupied = {}
    rivers = []
    for _, i, j in pool:
        if len(rivers) >= count:
            break
        x, y = -half + i * spacing, -half + j * spacing
        if any(math.hypot(x - sx, y - sy) < min_start for sx, sy in starts):
            continue
        cur = i * n + j
        if cur in occupied:
            continue
        cells = [cur]
        mouth, join = "basin", -1
        for _ in range(n * n):
            if flat[cur] <= sl + 0.5:
                mouth = "sea"
                break
            d = down[cur]
            if d < 0:
                mouth = "edge"
                break
            cells.append(d)
            if d in occupied:
                join = occupied[d]
                mouth = "river"
                break
            cur = d
        if len(cells) < (6 if mouth == "river" else 8):
            continue
        rid = len(rivers)
        for c in (cells[:-1] if join >= 0 else cells):
            occupied[c] = rid
        starts.append((x, y))
        rivers.append({"id": rid, "cells": cells, "mouth": mouth, "joins": join})

    seed_z = (settings.seed % 9973) * 0.11
    for river in rivers:
        coords = []
        for c in river["cells"]:
            i, j = divmod(c, n)
            coords.append((-half + i * spacing, -half + j * spacing, math.log(max(1, acc[c])) / log_max))
        smooth = resample_polyline(chaikin(coords, 2), spacing * 0.5)
        points = []
        for x, y, f in smooth:
            f = clamp(f, 0.0, 1.0)
            var = 1.0 + 0.18 * noise.noise(Vector((x / (ws * 0.02), y / (ws * 0.02), river["id"] * 3.1 + seed_z)))
            width = max(settings.river_width * (0.45 + 0.55 * f) * var, spacing * 0.4)
            depth = settings.river_depth * (0.55 + 0.45 * f) * (0.9 + 0.1 * var)
            points.append((x, y, width, depth))
        river["points"] = points
        river["length"] = polyline_length(points)
        river["source"] = (points[0][0], points[0][1]) if points else (0.0, 0.0)
    return [r for r in rivers if len(r["points"]) >= 2]


def carve_rivers(heights, rivers, settings, half, spacing):
    """Carves smooth channels: flat deep bed, smoothstep banks, monotonic bed along flow.

    Returns a label grid with the river id of each channel cell (-1 elsewhere).
    """
    n = len(heights)
    labels = [[-1] * n for _ in range(n)]
    for river in rivers:
        pts = river["points"]
        beds, waters, half_widths, grounds = [], [], [], []
        bed_hw, outer_hw, overbank = [], [], []
        prev_bed = prev_water = float("inf")
        for x, y, w, d in pts:
            g = sample_terrain(heights, x, y, half, spacing)
            grounds.append(g)
            bed = min(g - d, prev_bed)
            bed = max(bed, g - d * 3.0)
            water = min(prev_water, bed + d * 0.62)
            prev_bed, prev_water = bed, water
            beds.append(bed)
            waters.append(water)

        targets = {}
        rid = river["id"]
        for (x, y, w, d), bed in zip(pts, beds):
            # Broad, grid-supported profile: the flat bed spans >= 1.5 cells and the banks >= 2.5 cells,
            # so even steep terrain gets several vertices across the channel (no trench).
            r_in = max(w * 0.5, spacing * 0.5)
            r_out = r_in + max(w * 0.9, spacing * 1.7)
            g = grounds[len(bed_hw)]
            water = waters[len(bed_hw)]
            if g - bed > 1e-6 and water < g:
                need = (g - water) / (g - bed)  # carving weight where terrain == water_z
                wet = r_in + _inverse_smoothstep(1.0 - need) * (r_out - r_in)
                spill = False
            else:
                wet, spill = r_out, True
            bed_hw.append(r_in)
            outer_hw.append(r_out)
            overbank.append(spill)
            half_widths.append(wet)
            label_r = max(r_in, spacing * 0.55)
            gx, gy = (x + half) / spacing, (y + half) / spacing
            rad = int(r_out / spacing) + 1
            i0, i1 = max(0, int(gx) - rad), min(n - 1, int(gx) + rad + 1)
            j0, j1 = max(0, int(gy) - rad), min(n - 1, int(gy) + rad + 1)
            for i in range(i0, i1 + 1):
                px = -half + i * spacing
                hrow = heights[i]
                for j in range(j0, j1 + 1):
                    py = -half + j * spacing
                    dist = math.hypot(px - x, py - y)
                    if dist >= r_out:
                        continue
                    if dist <= label_r and labels[i][j] < 0:
                        labels[i][j] = rid
                    h = hrow[j]
                    if h <= bed:
                        continue
                    wgt = 1.0 if dist <= r_in else 1.0 - smoothstep01((dist - r_in) / (r_out - r_in))
                    tgt = h - (h - bed) * wgt
                    key = i * n + j
                    prev = targets.get(key)
                    if prev is None or tgt < prev:
                        targets[key] = tgt
        for key, tgt in targets.items():
            i, j = divmod(key, n)
            if tgt < heights[i][j]:
                heights[i][j] = tgt
        river["bed_z"] = beds
        river["water_z"] = waters
        river["half_widths"] = half_widths
        river["wet_half_widths"] = half_widths
        river["bed_half_widths"] = bed_hw
        river["outer_half_widths"] = outer_hw
        river["ground_z"] = grounds
        river["overbank"] = overbank
    return labels


def distance_field(labels, spacing):
    """Two-pass chamfer distance transform with label propagation. O(N)."""
    n = len(labels)
    inf = float("inf")
    if not any(v >= 0 for row in labels for v in row):
        return [[inf] * n for _ in range(n)], [[-1] * n for _ in range(n)]
    dist = [[0.0 if v >= 0 else inf for v in row] for row in labels]
    lab = [row[:] for row in labels]
    a, b = spacing, spacing * SQRT2
    for i in range(n):
        drow, lrow = dist[i], lab[i]
        prow = dist[i - 1] if i > 0 else None
        plab = lab[i - 1] if i > 0 else None
        for j in range(n):
            v = drow[j]
            if v == 0.0:
                continue
            l = lrow[j]
            if j > 0 and drow[j - 1] + a < v:
                v, l = drow[j - 1] + a, lrow[j - 1]
            if prow is not None:
                if prow[j] + a < v:
                    v, l = prow[j] + a, plab[j]
                if j > 0 and prow[j - 1] + b < v:
                    v, l = prow[j - 1] + b, plab[j - 1]
                if j < n - 1 and prow[j + 1] + b < v:
                    v, l = prow[j + 1] + b, plab[j + 1]
            drow[j], lrow[j] = v, l
    for i in range(n - 1, -1, -1):
        drow, lrow = dist[i], lab[i]
        nrow = dist[i + 1] if i < n - 1 else None
        nlab = lab[i + 1] if i < n - 1 else None
        for j in range(n - 1, -1, -1):
            v = drow[j]
            if v == 0.0:
                continue
            l = lrow[j]
            if j < n - 1 and drow[j + 1] + a < v:
                v, l = drow[j + 1] + a, lrow[j + 1]
            if nrow is not None:
                if nrow[j] + a < v:
                    v, l = nrow[j] + a, nlab[j]
                if j < n - 1 and nrow[j + 1] + b < v:
                    v, l = nrow[j + 1] + b, nlab[j + 1]
                if j > 0 and nrow[j - 1] + b < v:
                    v, l = nrow[j - 1] + b, nlab[j - 1]
            drow[j], lrow[j] = v, l
    return dist, lab


def classify_biome(height, slope, moisture, temp_noise, y, half, settings):
    temp = climate_temperature(height, y, half, temp_noise, settings)
    if height < settings.sea_level:
        return "OceanFloor"
    if height < settings.sea_level + 5.0:
        return "Beach"
    if height > settings.sea_level + 112.0 or (temp < 0.19 and height > settings.sea_level + 50.0):
        return "Snow"
    if slope > 0.72 or height > settings.sea_level + 86.0:
        return "Rock"
    if temp > 0.63 and moisture < 0.30:
        return "Desert"
    if moisture > 0.78 and height < settings.sea_level + 31.0 and slope < 0.24:
        return "Marsh"
    if moisture > 0.53 and height < settings.sea_level + 78.0:
        return "ForestFloor"
    return "Grassland"


def build_biome_grid(heights, moisture, temp_noise, half, spacing, settings):
    n = len(heights)
    biomes = [["Grassland"] * n for _ in range(n)]
    slopes = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            y = -half + j * spacing
            sl = slope_at(heights, i, j, spacing)
            slopes[i][j] = sl
            biomes[i][j] = classify_biome(
                heights[i][j], sl, moisture[i][j], temp_noise[i][j], y, half, settings,
            )
    return biomes, slopes


# -----------------------------------------------------------------------------
# Route planning and ribbons for roads/rivers


def astar_land_route(heights, start, goal, spacing, sea_level, river_dist=None, river_clear=0.0,
                     step=1, margin_frac=0.35):
    """A* on a (optionally coarsened) grid. start/goal are full-grid (i, j).

    Cost penalises slope quadratically, very steep steps, high altitude and river
    crossings; water cells are impassable. Search is bounded to a padded box.
    Returns a list of full-grid (i, j) cells, or [] if no route exists.
    """
    n = len(heights)
    m = (n - 1) // step + 1
    si = int(clamp(round(start[0] / step), 0, m - 1))
    sj = int(clamp(round(start[1] / step), 0, m - 1))
    gi = int(clamp(round(goal[0] / step), 0, m - 1))
    gj = int(clamp(round(goal[1] / step), 0, m - 1))
    span = max(abs(gi - si), abs(gj - sj))
    pad = int(span * margin_frac) + 6
    lo_i, hi_i = max(0, min(si, gi) - pad), min(m - 1, max(si, gi) + pad)
    lo_j, hi_j = max(0, min(sj, gj) - pad), min(m - 1, max(sj, gj) + pad)
    cs = spacing * step
    start_key, goal_key = si * m + sj, gi * m + gj
    g = {start_key: 0.0}
    came = {}
    heap = [(0.0, 0.0, start_key)]
    found = False
    while heap:
        _, gc, cur = heapq.heappop(heap)
        if gc > g.get(cur, float("inf")) + 1e-9:
            continue
        if cur == goal_key:
            found = True
            break
        ci, cj = divmod(cur, m)
        h_cur = heights[ci * step][cj * step]
        for di, dj, dl in NEIGHBORS8:
            ni, nj = ci + di, cj + dj
            if ni < lo_i or nj < lo_j or ni > hi_i or nj > hi_j:
                continue
            key = ni * m + nj
            fi, fj = ni * step, nj * step
            hn = heights[fi][fj]
            if hn <= sea_level + 1.0 and key != goal_key:
                continue
            length = dl * cs
            s = abs(hn - h_cur) / length
            cost = length * (1.0 + 10.0 * s * s + max(0.0, s - 0.2) * 30.0
                             + max(0.0, hn - sea_level - 95.0) * 0.02)
            if river_dist is not None and river_dist[fi][fj] < river_clear:
                cost += cs * 4.0
            ng = gc + cost
            if ng < g.get(key, float("inf")):
                g[key] = ng
                came[key] = cur
                heapq.heappush(heap, (ng + math.hypot(gi - ni, gj - nj) * cs, ng, key))
    if not found:
        return []
    path = [goal_key]
    while path[-1] != start_key:
        path.append(came[path[-1]])
    path.reverse()
    return [(divmod(k, m)[0] * step, divmod(k, m)[1] * step) for k in path]


def append_ribbon(verts, faces, path_xy, elevation_fn, total_width, z_offset=0.25,
                  widths=None, z_values=None, uvs=None):
    """Ribbon along a polyline. Per-point widths/z optional; z_values entries may be None
    (sample terrain on each side) or a float (flat cross-section, e.g. water/bridges)."""
    if len(path_xy) < 2:
        return
    start = len(verts)
    v_acc = 0.0
    for index, (x, y) in enumerate(path_xy):
        if index == 0:
            dx, dy = path_xy[1][0] - x, path_xy[1][1] - y
        elif index == len(path_xy) - 1:
            dx, dy = x - path_xy[index - 1][0], y - path_xy[index - 1][1]
        else:
            dx = path_xy[index + 1][0] - path_xy[index - 1][0]
            dy = path_xy[index + 1][1] - path_xy[index - 1][1]
        length = math.hypot(dx, dy)
        if length < 1e-6:
            dx, dy, length = 1.0, 0.0, 1.0
        px, py = -dy / length, dx / length
        hw = (widths[index] if widths else total_width) * 0.5
        lx, ly = x + px * hw, y + py * hw
        rx, ry = x - px * hw, y - py * hw
        zv = z_values[index] if z_values else None
        if zv is None:
            verts.append((lx, ly, elevation_fn(lx, ly) + z_offset))
            verts.append((rx, ry, elevation_fn(rx, ry) + z_offset))
        else:
            verts.append((lx, ly, zv))
            verts.append((rx, ry, zv))
        if index > 0:
            v_acc += math.hypot(x - path_xy[index - 1][0], y - path_xy[index - 1][1])
        if uvs is not None:
            vv = v_acc / max(0.5, hw * 2.0)
            uvs.append((0.0, vv))
            uvs.append((1.0, vv))
    for index in range(len(path_xy) - 1):
        a = start + index * 2
        faces.append((a, a + 1, a + 3, a + 2))


def build_river_mesh(rivers, heights, half, spacing, settings):
    """Superfície da água com seção transversal de 7 pontos.

    UV.x atravessa o rio (0..1) e UV.y cresce rio abaixo a cada ~12 m — o
    contrato que o shader de correnteza do jogo usa para cor por profundidade,
    espuma nas margens e fluxo. Antes era uma fita de 2 vértices com o
    material do oceano: um mesh azul chapado por cima do canal.
    """
    verts, faces, uvs = [], [], []
    across = (-1.0, -0.66, -0.33, 0.0, 0.33, 0.66, 1.0)
    for river in rivers:
        pts = river["points"]
        if len(pts) < 2:
            continue
        start = len(verts)
        travelled = 0.0
        for index, point in enumerate(pts):
            x, y = point[0], point[1]
            if index == 0:
                dx, dy = pts[1][0] - x, pts[1][1] - y
            elif index == len(pts) - 1:
                dx, dy = x - pts[index - 1][0], y - pts[index - 1][1]
            else:
                dx = pts[index + 1][0] - pts[index - 1][0]
                dy = pts[index + 1][1] - pts[index - 1][1]
                travelled += math.hypot(x - pts[index - 1][0], y - pts[index - 1][1])
            length = math.hypot(dx, dy) or 1.0
            px, py = -dy / length, dx / length
            hw = min(river["half_widths"][index], river["bed_half_widths"][index] * 1.02)
            water_z = river["water_z"][index]
            for off in across:
                verts.append((x + px * off * hw, y + py * off * hw,
                              water_z + (1.0 - off * off) * 0.07))
                uvs.append(((off + 1.0) * 0.5, travelled / 12.0))
        for index in range(len(pts) - 1):
            row = start + index * len(across)
            nxt = row + len(across)
            for k in range(len(across) - 1):
                faces.append((row + k, nxt + k, nxt + k + 1, row + k + 1))
    return verts, faces, uvs


def create_river_details(collection, rivers, heights, half, spacing, settings, rng):
    """Detalhe de margem igual ao do mundo do jogo: leito de cascalho, faixa de
    terra molhada, espuma nas bordas/corredeiras, juncos, pedras e troncos.
    Sem isto o rio do Blender era só a lâmina de água sobre o canal pintado.
    """
    bed_verts, bed_faces, bed_uvs = [], [], []
    bank_verts, bank_faces, bank_mats, bank_uvs = [], [], [], []
    foam_verts, foam_faces, foam_uvs = [], [], []
    trunks, canopy = _MeshBuilder(), _MeshBuilder()
    counts = {"reeds": 0, "rocks": 0, "logs": 0}

    def strip(verts, faces, uvs, rows, mats=None, mat_index=0):
        start = len(verts)
        for row in rows:
            for (x, y, z, u, v) in row:
                verts.append((x, y, z))
                uvs.append((u, v))
        width = len(rows[0])
        for i in range(len(rows) - 1):
            for k in range(width - 1):
                a = start + i * width + k
                faces.append((a, a + width, a + width + 1, a + 1))
                if mats is not None:
                    mats.append(mat_index)

    for river in rivers:
        pts = river["points"]
        if len(pts) < 2:
            continue
        bed_rows, foam_l, foam_r = [], [], []
        bank_rows = {(-1, 0): [], (-1, 1): [], (1, 0): [], (1, 1): []}
        travelled = 0.0
        for index, point in enumerate(pts):
            x, y = point[0], point[1]
            if index == 0:
                dx, dy = pts[1][0] - x, pts[1][1] - y
            elif index == len(pts) - 1:
                dx, dy = x - pts[index - 1][0], y - pts[index - 1][1]
            else:
                dx = pts[index + 1][0] - pts[index - 1][0]
                dy = pts[index + 1][1] - pts[index - 1][1]
                travelled += math.hypot(x - pts[index - 1][0], y - pts[index - 1][1])
            length = math.hypot(dx, dy) or 1.0
            tx, ty = dx / length, dy / length
            px, py = -ty, tx
            hw = min(river["half_widths"][index], river["bed_half_widths"][index] * 1.02)
            water_z = river["water_z"][index]
            bed_z = river["bed_z"][index]
            v = travelled / 12.0
            bed_rows.append([
                (x + px * off * hw * 1.18, y + py * off * hw * 1.18,
                 bed_z + 0.06 + off * off * 0.5, (off + 1.0) * 0.5, v)
                for off in (-1.0, -0.5, 0.0, 0.5, 1.0)])
            for sign, foam_rows in ((-1, foam_l), (1, foam_r)):
                foam_rows.append([
                    (x + px * sign * hw * f, y + py * sign * hw * f,
                     water_z + 0.09, 0.0 if f < 0.95 else 1.0, v)
                    for f in (0.93, 0.995)])
                for band, (f0, f1) in enumerate(((0.95, 1.22), (1.22, 1.65))):
                    row = []
                    for f in (f0, f1):
                        qx, qy = x + px * sign * hw * f, y + py * sign * hw * f
                        qz = sample_terrain(heights, qx, qy, half, spacing) + 0.09
                        row.append((qx, qy, qz, float(band), v))
                    bank_rows[(sign, band)].append(row)
            # Juncos, pedras e troncos espaçados ao longo do curso.
            if index % 1 == 0 and rng.random() < 0.85:
                roll = rng.random()
                sign = 1.0 if rng.random() < 0.5 else -1.0
                if roll < 0.45:
                    for _tuft in range(rng.randint(2, 5)):
                        qx = x + px * sign * hw * rng.uniform(0.9, 1.12) + tx * rng.uniform(-6, 6)
                        qy = y + py * sign * hw * rng.uniform(0.9, 1.12) + ty * rng.uniform(-6, 6)
                        for k in range(5):
                            ang = math.tau * k / 5.0
                            _add_cone(canopy, qx + math.cos(ang) * 0.22,
                                      qy + math.sin(ang) * 0.22, water_z - 0.3,
                                      0.055, 0.0, rng.uniform(1.4, 2.2), 4,
                                      rng.randrange(3), rng, jitter=0.1)
                        _add_cone(trunks, qx, qy, water_z + 0.85, 0.09, 0.0, 0.55, 5, 0, rng)
                        counts["reeds"] += 1
                elif roll < 0.72:
                    for _rock in range(rng.randint(1, 3)):
                        qx = x + px * rng.uniform(-0.95, 0.95) * hw + tx * rng.uniform(-6, 6)
                        qy = y + py * rng.uniform(-0.95, 0.95) * hw + ty * rng.uniform(-6, 6)
                        _add_rock(canopy, qx, qy, water_z - 0.55, rng)
                        counts["rocks"] += 1
                elif roll < 0.82:
                    qx = x + px * rng.uniform(-0.5, 0.5) * hw
                    qy = y + py * rng.uniform(-0.5, 0.5) * hw
                    _add_fallen_log(trunks, qx, qy, water_z - 0.25, rng)
                    counts["logs"] += 1
            # Espuma de corredeira onde a água cai forte.
            if index > 0:
                drop = river["water_z"][index - 1] - water_z
                seg_len = math.hypot(x - pts[index - 1][0], y - pts[index - 1][1])
                if drop / max(seg_len, 1.0) > 0.02 and rng.random() < 0.5:
                    for _patch in range(rng.randint(1, 3)):
                        cx = x + px * rng.uniform(-0.7, 0.7) * hw + tx * rng.uniform(-4, 4)
                        cy = y + py * rng.uniform(-0.7, 0.7) * hw + ty * rng.uniform(-4, 4)
                        r = rng.uniform(0.5, 1.1)
                        start = len(foam_verts)
                        for sx, sy in ((-1, -1.8), (1, -1.8), (1, 1.8), (-1, 1.8)):
                            foam_verts.append((cx + px * sx * r + tx * sy * r,
                                               cy + py * sx * r + ty * sy * r,
                                               water_z + 0.11))
                            foam_uvs.append((0.5, v))
                        foam_faces.append((start, start + 1, start + 2, start + 3))
        strip(bed_verts, bed_faces, bed_uvs, bed_rows)
        strip(foam_verts, foam_faces, foam_uvs, foam_l)
        strip(foam_verts, foam_faces, foam_uvs, foam_r)
        for (sign, band), rows in bank_rows.items():
            strip(bank_verts, bank_faces, bank_uvs, rows,
                  mats=bank_mats, mat_index=band)
    made = []
    specs = [
        ("OW_Riverbed", bed_verts, bed_faces, bed_uvs, ["OW_Riverbed"], None),
        ("OW_RiverBanks", bank_verts, bank_faces, bank_uvs,
         ["OW_RiverBank", "OW_RiverBankGrass"], bank_mats),
        ("OW_RiverFoam", foam_verts, foam_faces, foam_uvs, ["OW_RiverFoam"], None),
    ]
    for name, verts, faces, uvs, materials, mats in specs:
        if not verts:
            continue
        obj = make_object(name, verts, faces, collection, materials, mats, smooth=True)
        if obj:
            _apply_vertex_uvs(obj, uvs)
            obj["world_role"] = "river_detail"
            made.append(name)
    for name, builder, materials in (
            ("OW_RiverReeds", canopy, CANOPY_MATERIALS),
            ("OW_RiverLogs", trunks, ["OW_Trunk"])):
        if not builder.verts:
            continue
        obj = make_object(name, builder.verts, builder.faces, collection,
                          materials, builder.mats, smooth=True)
        if obj:
            _apply_vertex_uvs(obj, builder.uvs)
            obj["world_role"] = "river_detail"
            obj["reed_count"] = counts["reeds"]
            obj["rock_count"] = counts["rocks"]
            obj["log_count"] = counts["logs"]
            made.append(name)
    print(f"[Overworld] detalhe de rio: {counts['reeds']} juncos, "
          f"{counts['rocks']} pedras, {counts['logs']} troncos")
    return made


# -----------------------------------------------------------------------------
# Settlements and roads (data)


def choose_settlements(heights, biomes, slopes, settings, half, spacing, rng, river_dist, coast_dist):
    n = len(heights)
    wanted = settings.settlement_count
    if wanted <= 0:
        return []
    ws = settings.world_size
    sl = settings.sea_level
    affinity = getattr(settings, "settlement_water_affinity", 0.7)
    channel = settings.river_width * 0.9 if settings.generate_rivers else 0.0
    step = 3 if n <= 257 else 4
    candidates = []
    for i in range(3, n - 3, step):
        for j in range(3, n - 3, step):
            h = heights[i][j]
            rel = h - sl
            if rel < 6.0 or rel > 104.0:
                continue
            slope = slopes[i][j]
            if slope > 0.30:
                continue
            x, y = -half + i * spacing, -half + j * spacing
            if max(abs(x / half), abs(y / half)) > 0.88:
                continue
            rd, cd = river_dist[i][j], coast_dist[i][j]
            if rd < max(channel, settings.river_width * 1.2 + spacing * 1.5 + 6) or cd < spacing * 2.0:
                continue
            # A city needs buildable land around the centre, not just one flat cell.
            support = []
            support_radius = min(90.0, ws * 0.065)
            for ox in (-support_radius, 0.0, support_radius):
                for oy in (-support_radius, 0.0, support_radius):
                    xx, yy = x + ox, y + oy
                    ii, jj = nearest_cell(xx, yy, half, spacing, n)
                    support.append(heights[ii][jj] > sl + 4 and slopes[ii][jj] < 0.24 and
                                   river_dist[ii][jj] > settings.river_width * 1.2 + 4)
            capacity = sum(support) / len(support)
            if capacity < (0.55 if ws >= 2048 else 0.33):
                continue
            flatness = 1.0 - slope / 0.30
            elev = clamp(1.0 - abs(rel - 22.0) / 90.0, 0.0, 1.0)
            fresh = math.exp(-rd / (ws * 0.03)) if rd != float("inf") else 0.0
            coast = math.exp(-cd / (ws * 0.04)) * 0.6
            bonus = BIOME_SETTLEMENT_BONUS.get(biomes[i][j], 0.0)
            score = (1.4 * flatness + 1.5 * capacity + 0.8 * elev + (1.2 * fresh + coast) * affinity
                     + bonus + rng.uniform(0.0, 0.25))
            candidates.append((score, i, j, x, y, h, slope, biomes[i][j], rd, cd))
    if not candidates:
        return []
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))

    selected = []
    min_distance = max(110.0, ws * 0.045)
    remaining = candidates
    while remaining and len(selected) < wanted:
        if not selected:
            pick = remaining[0]
        else:
            # Balance inhabitable regions rather than taking all the highest scores
            # from one fertile valley. Hard separation is never relaxed away.
            ranked = []
            for c in remaining:
                distance = min(math.hypot(c[3] - s[3], c[4] - s[4]) for s in selected)
                if distance >= min_distance:
                    ranked.append((c[0] + min(2.0, distance / (ws * 0.20)), c))
            if not ranked:
                break
            pick = max(ranked, key=lambda entry: entry[0])[1]
        selected.append(pick)
        remaining = [c for c in remaining if c is not pick and
                     math.hypot(c[3] - pick[3], c[4] - pick[4]) >= min_distance]

    sites = []
    for score, i, j, x, y, h, slope, biome, rd, cd in selected:
        info = {"score": score, "river_dist": rd, "coast_dist": cd}
        sites.append((i, j, x, y, h, slope, biome, info))
    return sites


def plan_roads(settlements, heights, settings, half, spacing, river_dist):
    if not settings.generate_roads or len(settlements) < 2:
        return []
    n = len(heights)
    # Minimum spanning tree (Prim): todos os assentamentos ficam ligados.
    count = len(settlements)
    connected = [False] * count
    connected[0] = True
    best = [(math.hypot(settlements[0][2] - s[2], settlements[0][3] - s[3]), 0) for s in settlements]
    edges = []
    for _ in range(count - 1):
        pick, pick_d = -1, float("inf")
        for b in range(count):
            if not connected[b] and best[b][0] < pick_d:
                pick, pick_d = b, best[b][0]
        if pick < 0:
            break
        connected[pick] = True
        edges.append((best[pick][1], pick))
        for b in range(count):
            if not connected[b]:
                d = math.hypot(settlements[pick][2] - settlements[b][2], settlements[pick][3] - settlements[b][3])
                if d < best[b][0]:
                    best[b] = (d, pick)

    # Quelques routes secondaires rendent le réseau moins strictement arborescent.
    edge_set = {tuple(sorted(e)) for e in edges}
    rng = random.Random(settings.seed ^ 0x5A17)
    for a in range(count):
        for b in range(a + 1, count):
            if (a, b) in edge_set:
                continue
            sa, sb = settlements[a], settlements[b]
            distance = math.hypot(sa[2] - sb[2], sa[3] - sb[3])
            if distance < settings.world_size * 0.34 and rng.random() < 0.16:
                edges.append((a, b))
                edge_set.add((a, b))

    step = 1 if n <= 257 else 2
    river_clear = settings.river_width * 0.8 if settings.generate_rivers else 0.0
    roads = []
    for a, b in edges:
        sa, sb = settlements[a], settlements[b]
        cells = astar_land_route(heights, (sa[0], sa[1]), (sb[0], sb[1]), spacing, settings.sea_level,
                                 river_dist, river_clear, step)
        fallback = not cells
        if cells:
            coords = [(-half + i * spacing, -half + j * spacing) for i, j in cells]
            coords[0] = (sa[2], sa[3])
            coords[-1] = (sb[2], sb[3])
        else:
            coords = [(sa[2], sa[3]), (sb[2], sb[3])]
        points = resample_polyline(chaikin(coords, 3), spacing * 0.5)
        roads.append({"a": a, "b": b, "points": points, "length": polyline_length(points), "fallback": fallback})
    return roads


def rasterize_road_mask(roads, n, half, spacing, road_width):
    """Per-vertex 0..1 road coverage with a soft feathered edge."""
    mask = [[0.0] * n for _ in range(n)]
    if not roads:
        return mask
    hw = road_width * 0.5
    feather = max(spacing * 0.75, road_width * 0.5)
    reach = hw + feather
    rad = int(reach / spacing) + 1
    for road in roads:
        for x, y in road["points"]:
            gx, gy = (x + half) / spacing, (y + half) / spacing
            for i in range(max(0, int(gx) - rad), min(n - 1, int(gx) + rad + 1) + 1):
                px = -half + i * spacing
                row = mask[i]
                for j in range(max(0, int(gy) - rad), min(n - 1, int(gy) + rad + 1) + 1):
                    d = math.hypot(px - x, -half + j * spacing - y)
                    if d >= reach:
                        continue
                    m = 1.0 if d <= hw else 1.0 - smoothstep01((d - hw) / feather)
                    if m > row[j]:
                        row[j] = m
    return mask


ROAD_MAX_GRADE = 0.10  # inclinação máxima do perfil da estrada (10%); o resto vira corte e aterro


def _footprint_range(heights, item, half, spacing):
    """Faixa de altura (min, max) sob a pegada girada de um lote, campo ou muralha."""
    right, back = _settlement_axes(item["angle"])
    values = []
    for u in (-0.5, 0.0, 0.5):
        for v in (-0.5, 0.0, 0.5):
            x = item["x"] + right[0] * u * item["width"] + back[0] * v * item["depth"]
            y = item["y"] + right[1] * u * item["width"] + back[1] * v * item["depth"]
            values.append(sample_terrain(heights, x, y, half, spacing))
    return min(values), max(values)


def grade_roads(heights, roads, river_dist, settings, half, spacing):
    """Terraplanagem das estradas: o perfil longitudinal segue o terreno suavizado com inclinação
    limitada, e a faixa da estrada fica plana no sentido transversal (corte e aterro). As margens
    fazem transição suave até o relevo natural. Rios e a costa não são alterados."""
    strength = clamp(float(getattr(settings, "road_grading", 1.0)), 0.0, 1.0)
    if strength <= 0.0 or not roads:
        return
    n = len(heights)
    sl = settings.sea_level
    river_clear = settings.river_width * 1.5 if settings.generate_rivers else -1.0
    half_w = settings.road_width * 0.5
    core = max(half_w, spacing * 0.5)
    shoulder = max(spacing, 6.0)
    reach = core + shoulder
    step = max(1.0, spacing * 0.5)
    win = spacing * 3.0
    best = {}  # (i, j) -> (distância à estrada, altura alvo)
    for road in roads:
        pts = resample_polyline(road["points"], step)
        if len(pts) < 2:
            continue
        s = [0.0]
        for a, b in zip(pts[:-1], pts[1:]):
            s.append(s[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        ground = [sample_terrain(heights, x, y, half, spacing) for x, y in pts]
        # Suavização ao longo da estrada (média triangular numa janela de ~3 células).
        smooth = []
        lo = hi = 0
        for k in range(len(pts)):
            while s[k] - s[lo] > win:
                lo += 1
            while hi < len(pts) - 1 and s[hi + 1] - s[k] <= win:
                hi += 1
            acc = wsum = 0.0
            for q in range(lo, hi + 1):
                w = 1.0 - abs(s[q] - s[k]) / win
                if w > 0.0:
                    acc += ground[q] * w
                    wsum += w
            smooth.append(acc / wsum)
        # Limite de inclinação nos dois sentidos: a estrada sobe e desce sem degraus.
        z = list(smooth)
        for k in range(1, len(z)):
            lim = ROAD_MAX_GRADE * (s[k] - s[k - 1])
            z[k] = clamp(z[k], z[k - 1] - lim, z[k - 1] + lim)
        for k in range(len(z) - 2, -1, -1):
            lim = ROAD_MAX_GRADE * (s[k + 1] - s[k])
            z[k] = clamp(z[k], z[k + 1] - lim, z[k + 1] + lim)
        rad = int(reach / spacing) + 1
        for (x, y), target in zip(pts, z):
            gi = int(round((x + half) / spacing))
            gj = int(round((y + half) / spacing))
            for i in range(max(0, gi - rad), min(n - 1, gi + rad) + 1):
                px = -half + i * spacing
                for j in range(max(0, gj - rad), min(n - 1, gj + rad) + 1):
                    d = math.hypot(px - x, -half + j * spacing - y)
                    if d >= reach:
                        continue
                    prev = best.get((i, j))
                    if prev is None or d < prev[0]:
                        best[(i, j)] = (d, target)
    for (i, j), (d, target) in best.items():
        if river_dist is not None and settings.generate_rivers and river_dist[i][j] < river_clear:
            continue
        w = 1.0 if d <= core else 1.0 - smoothstep01((d - core) / shoulder)
        h = heights[i][j]
        nh = h + (target - h) * w * strength
        if (h - sl) * (nh - sl) < 0.0:
            continue
        heights[i][j] = nh


def flatten_settlement_pads(heights, settlements, settings, half, spacing, river_dist):
    """Terraplanagem das povoações: toda a área construída (lotes, ruas internas, muralha e campos)
    fica num único nível, a mediana do terreno, com transição suave até o relevo natural.
    Assim as construções assentam direto no chão, sem calços."""
    n = len(heights)
    sl = settings.sea_level
    # Só o leito e a margem do rio ficam de fora (mesmo critério dos lotes); a área construída pode ser nivelada.
    river_clear = settings.river_width * 1.05 + 2.0 if settings.generate_rivers else -1.0
    blend = spacing * 3.0
    for site in settlements:
        layout = site[7].get("layout", {})
        cx, cy = site[2], site[3]
        pad = float(layout.get("radius", 0.0))
        if pad <= 0.0:
            continue
        items = list(layout.get("lots", [])) + list(layout.get("fields", []))
        for item in items:
            reach_item = math.hypot(item["x"] - cx, item["y"] - cy) + 0.5 * math.hypot(item["width"], item["depth"])
            pad = max(pad, reach_item)
        pad = max(pad, float(layout.get("wall_radius", 0.0)) * 1.12)
        pad += 10.0
        reach = pad + blend
        lo_i = max(0, int((cx - reach + half) / spacing))
        hi_i = min(n - 1, int((cx + reach + half) / spacing) + 1)
        lo_j = max(0, int((cy - reach + half) / spacing))
        hi_j = min(n - 1, int((cy + reach + half) / spacing) + 1)
        cells = []
        for i in range(lo_i, hi_i + 1):
            x = -half + i * spacing
            for j in range(lo_j, hi_j + 1):
                y = -half + j * spacing
                d = math.hypot(x - cx, y - cy)
                if d >= reach:
                    continue
                if river_dist is not None and settings.generate_rivers and river_dist[i][j] < river_clear:
                    continue
                cells.append((i, j, d))
        inner = sorted(heights[i][j] for i, j, d in cells if d <= pad and heights[i][j] > sl + 1.0)
        if len(inner) < 4:
            continue
        target = inner[len(inner) // 2]
        for i, j, d in cells:
            w = 1.0 if d <= pad else 1.0 - smoothstep01((d - pad) / blend)
            h = heights[i][j]
            nh = h + (target - h) * w
            if w < 1.0 and (h - sl) * (nh - sl) < 0.0:
                continue  # a transição não atravessa o nível do mar; o miolo da povoação sempre fica plano
            heights[i][j] = nh
        # Lotes que ainda pegam a margem do rio (leito no meio da pegada) são retirados em vez de ficarem tortos.
        kept_lots = []
        for lot in layout.get("lots", []):
            lo, hi = _footprint_range(heights, lot, half, spacing)
            if hi - lo <= 0.15:
                kept_lots.append(lot)
        layout["lots"] = kept_lots
        kept_fields = []
        for field in layout.get("fields", []):
            lo, hi = _footprint_range(heights, field, half, spacing)
            if hi - lo <= 0.15:
                field["ground"] = (lo, hi)
                kept_fields.append(field)
        layout["fields"] = kept_fields


def road_z_profile(points, heights, river_dist, settings, half, spacing, z_offset=0.34):
    """Per-point z override: None = drape on terrain; float = flat bridge deck over rivers."""
    n = len(heights)
    clear = settings.river_width * 1.1 if settings.generate_rivers else -1.0
    over = []
    for x, y in points:
        i, j = nearest_cell(x, y, half, spacing, n)
        over.append(river_dist[i][j] < clear)
    z = [None] * len(points)
    bridges = 0
    k = 0
    while k < len(points):
        if not over[k]:
            k += 1
            continue
        s = k
        while k < len(points) and over[k]:
            k += 1
        e = k  # exclusive
        a_idx, b_idx = max(0, s - 1), min(len(points) - 1, e)
        za = sample_terrain(heights, points[a_idx][0], points[a_idx][1], half, spacing) + z_offset
        zb = sample_terrain(heights, points[b_idx][0], points[b_idx][1], half, spacing) + z_offset
        span = max(1, b_idx - a_idx)
        for q in range(s, e):
            t = (q - a_idx) / span
            ground = sample_terrain(heights, points[q][0], points[q][1], half, spacing) + z_offset
            z[q] = max(ground, za + (zb - za) * t)
        bridges += 1
    return z, bridges


# -----------------------------------------------------------------------------
# World props, vegetation, settlements and points of interest


def forest_field(x, y, settings):
    """0..1 forest density: uneven patches with open clearings between them."""
    seed_z = (settings.seed % 9973) * 0.13 + 41.0
    v = fractal2d(x, y, settings.world_size * 0.075, 17.3, -9.1, seed_z, 4)
    return smoothstep01((v + 0.12) / 0.34)


def plan_witch_hut(heights, biomes, slopes, settlements, settings, half, spacing, river_dist, road_hash):
    """Witch hut site: the densest forest core that is flat, away from roads, rivers and towns."""
    n = len(heights)
    river_clear = settings.river_width * 1.5 + 10.0 if settings.generate_rivers else -1.0
    best, best_score = None, -1.0
    for i in range(4, n - 4, 2):
        x = -half + i * spacing
        for j in range(4, n - 4, 2):
            if biomes[i][j] != "ForestFloor" or slopes[i][j] > 0.3:
                continue
            if heights[i][j] <= settings.sea_level + 6.0:
                continue
            y = -half + j * spacing
            if settlements and any(math.hypot(x - s[2], y - s[3]) <
                                   s[7].get("layout", {}).get("radius", 0) + 45 for s in settlements):
                continue
            if river_dist is not None and river_dist[i][j] < river_clear:
                continue
            if road_hash is not None and road_hash.near(x, y, settings.road_width * 0.5 + 16.0):
                continue
            score = forest_field(x, y, settings)
            if score > best_score:
                best, best_score = (x, y), score
    if best is None:
        return None
    return (best[0], best[1], sample_terrain(heights, best[0], best[1], half, spacing))


def create_witch_hut(collection, x, y, z, rng):
    verts, faces, mids = [], [], []
    # Material slots: 0 stone, 1 light stone, 2 wood, 3 dark, 4 cloth.
    add_box_geometry(verts, faces, mids, x, y, z, 4.4, 3.8, 0.9, 0)                  # stone plinth
    add_box_geometry(verts, faces, mids, x, y, z + 0.9, 3.4, 3.0, 2.6, 2)            # timber walls
    add_cone_geometry(verts, faces, mids, x, y, z + 3.5, 2.9, 0.0, 2.8, 6, 3,
                      rng.uniform(0.0, math.pi))                                     # steep roof
    add_box_geometry(verts, faces, mids, x + 1.1, y + 0.9, z + 4.0, 0.6, 0.6, 2.4, 0)  # chimney
    add_box_geometry(verts, faces, mids, x - 0.4, y - 1.52, z + 0.9, 0.9, 0.14, 1.8, 3)  # door
    add_cone_geometry(verts, faces, mids, x + 2.4, y - 2.3, z, 0.6, 0.45, 0.9, 6, 0, 0.0)  # cauldron
    for k in range(4):                                                               # stake fence
        add_cone_geometry(verts, faces, mids, x - 2.4 + k * 0.9, y - 2.7, z, 0.08, 0.0, 1.3, 4, 2, 0.0)
    add_box_geometry(verts, faces, mids, x, y, z + 6.3, 0.12, 0.12, 1.8, 2)          # roof pole
    add_box_geometry(verts, faces, mids, x + 0.5, y, z + 7.2, 1.1, 0.06, 0.6, 4)     # cloth banner

    obj = make_object("OW_WitchHut", verts, faces, collection,
                      ["OW_Stone", "OW_StoneLight", "OW_Wood", "OW_EntranceDark", "OW_Cloth"], mids)
    if obj:
        obj["world_role"] = "poi_landmark"
        obj["poi_type"] = "witch_hut"
        assign_projected_uvs(obj, {0: 4.8, 1: 4.8, 2: 3.0}, "SurfaceUV")
    return obj


def _add_bush(bld, x, y, z, rng, snowy):
    """Arbusto baixo do sub-bosque: 1-2 bolhas nível 0, sem tronco."""
    for _ in range(rng.randint(1, 2)):
        r = rng.uniform(0.55, 1.15)
        _add_blob(bld, x + rng.uniform(-0.5, 0.5), y + rng.uniform(-0.5, 0.5),
                  z + r * 0.55, r, r, r * 0.72, rng.randrange(3), rng,
                  lumpy=0.24, level=0)
    if snowy:
        _add_blob(bld, x, y, z + 0.85, 0.55, 0.55, 0.25, 4, rng, lumpy=0.1, level=0)


def _add_rock(bld, x, y, z, rng):
    """Pedra aflorando: bolha achatada e irregular no material de pedra (índice 5)."""
    r = rng.uniform(0.5, 1.5)
    _add_blob(bld, x, y, z + r * 0.28, r, r * rng.uniform(0.7, 1.0), r * 0.55,
              5, rng, lumpy=0.32, level=0)


def _add_fallen_log(bld, x, y, z, rng):
    """Tronco caído no chão da floresta (cilindro horizontal de 6 lados)."""
    ang = rng.uniform(0.0, math.tau)
    length = rng.uniform(2.6, 4.6)
    radius = rng.uniform(0.16, 0.26)
    dx, dy = math.cos(ang), math.sin(ang)
    px, py = -dy, dx
    rings = []
    for t in (-0.5, 0.5):
        cx, cy = x + dx * length * t, y + dy * length * t
        ring = []
        for k in range(7):
            a = math.tau * k / 6
            ox = px * math.cos(a) * radius
            oy = py * math.cos(a) * radius
            oz = z + radius + math.sin(a) * radius
            ring.append(bld.vert((cx + ox, cy + oy, oz), (k / 6, t * length * 0.4)))
        rings.append(ring)
    for k in range(6):
        bld.face((rings[0][k], rings[0][k + 1], rings[1][k + 1], rings[1][k]), 0)


def create_vegetation(collection, heights, biomes, slopes, settings, half, spacing, rng,
                      river_dist=None, road_hash=None, settlements=None, climate=None, caves=None,
                      clear_center=None):
    density = settings.vegetation_density
    if density <= 0:
        return 0
    # Vegetação em chunks espaciais (grade 4x4) para o Godot conseguir
    # descartar por frustum o que está fora da câmera, em vez de um nó único
    # com a floresta inteira.
    chunk_size = max(256.0, float(settings.world_size) / 4.0)
    chunks = {}

    def builders_for(x, y):
        key = (int((x + half) // chunk_size), int((y + half) // chunk_size))
        if key not in chunks:
            chunks[key] = [_MeshBuilder(), _MeshBuilder(), 0]
        return chunks[key]

    n = len(heights)
    river_clear = settings.river_width * 1.0 + 3.0 if settings.generate_rivers else -1.0
    road_clear = settings.road_width * 0.5 + 4.0
    made = 0
    details = 0

    def blocked(x, y, i, j):
        if river_dist is not None and river_dist[i][j] < river_clear:
            return True
        if road_hash is not None and road_hash.near(x, y, road_clear):
            return True
        if clear_center is not None and math.hypot(x - clear_center[0], y - clear_center[1]) < clear_center[2]:
            return True
        if settlements and any(math.hypot(x - s[2], y - s[3]) <
                               s[7].get("layout", {}).get("radius", 0) + 6 for s in settlements):
            return True
        if caves and any(_cave_open_at(cv, x, y) for cv in caves):
            return True
        return False

    def plant(x, y, i, j, temp, snowiness, scale_mul=1.0):
        """Uma árvore + chance de sub-bosque ao redor (arbusto, muda, pedra, tronco)."""
        nonlocal made, details
        z = sample_terrain(heights, x, y, half, spacing) - 0.25
        scale = rng.uniform(0.72, 1.25) * scale_mul
        tree_h = rng.uniform(6.0, 10.5) * scale
        crown_r = rng.uniform(2.6, 4.3) * scale
        pine_chance = clamp((0.42 - temp) / 0.22, 0.0, 1.0) * 0.8
        if slopes[i][j] > 0.3:
            pine_chance += 0.15
        snowy = snowiness > 0.45
        chunk = builders_for(x, y)
        trunks, canopy = chunk[0], chunk[1]
        if rng.random() < min(0.95, pine_chance):
            _add_trunk(trunks, x, y, z, tree_h * 0.7, 0.16 * scale, rng)
            _add_pine(canopy, x, y, z, tree_h, crown_r, rng, snowy)
        else:
            _add_trunk(trunks, x, y, z, tree_h * 0.55, 0.22 * scale, rng)
            _add_broadleaf(canopy, x, y, z + tree_h * 0.66, tree_h, crown_r, rng, snowy)
        chunk[2] += 1
        made += 1
        # Sub-bosque: é o detalhe que faz a floresta parecer floresta de perto.
        roll = rng.random()
        if roll < 0.42:
            bx, by = x + rng.uniform(-3.4, 3.4), y + rng.uniform(-3.4, 3.4)
            bz = sample_terrain(heights, bx, by, half, spacing) - 0.15
            _add_bush(canopy, bx, by, bz, rng, snowy)
            details += 1
        elif roll < 0.56:
            sx, sy = x + rng.uniform(-4.2, 4.2), y + rng.uniform(-4.2, 4.2)
            sz = sample_terrain(heights, sx, sy, half, spacing) - 0.2
            sapling_h = rng.uniform(1.6, 3.0)
            _add_trunk(trunks, sx, sy, sz, sapling_h * 0.6, 0.07, rng)
            if rng.random() < 0.5:
                _add_pine(canopy, sx, sy, sz, sapling_h, rng.uniform(0.7, 1.1), rng, snowy)
            else:
                _add_blob(canopy, sx, sy, sz + sapling_h * 0.85, 0.85, 0.85, 0.7,
                          rng.randrange(3), rng, lumpy=0.22, level=0)
            details += 1
        elif roll < 0.64:
            rx, ry = x + rng.uniform(-3.6, 3.6), y + rng.uniform(-3.6, 3.6)
            rz = sample_terrain(heights, rx, ry, half, spacing) - 0.2
            _add_rock(canopy, rx, ry, rz, rng)
            details += 1
        elif roll < 0.70:
            lx, ly = x + rng.uniform(-3.2, 3.2), y + rng.uniform(-3.2, 3.2)
            lz = sample_terrain(heights, lx, ly, half, spacing) - 0.1
            _add_fallen_log(trunks, lx, ly, lz, rng)
            details += 1

    # v0.13.1: amostragem fina em coordenadas do mundo. Antes os candidatos
    # saíam da grade do terreno a cada 2 vértices (~43 m num mundo de 4096),
    # o que dava ~330 árvores no mapa inteiro — árvores dispersas, não floresta.
    # Agora o passo é ~8 m e o núcleo da mata fecha de verdade, com clareiras
    # onde o campo de floresta cai.
    step = clamp(spacing * 0.38, 6.0, 9.0)
    count = int((half * 2.0) / step)
    # O campo de floresta varia devagar (escala ~300 m): cache em grade grossa
    # evita recalcular o fractal para cada candidato da grade fina.
    patch_cache = {}

    def patch_at(ci, cj, x, y):
        key = (ci // 4, cj // 4)
        value = patch_cache.get(key)
        if value is None:
            value = forest_field(x, y, settings)
            patch_cache[key] = value
        return value
    for ci in range(count):
        x0 = -half + (ci + 0.5) * step
        i = clamp(int((x0 + half) / spacing), 0, n - 1)
        for cj in range(count):
            y0 = -half + (cj + 0.5) * step
            j = clamp(int((y0 + half) / spacing), 0, n - 1)
            biome = biomes[i][j]
            if biome not in ("ForestFloor", "Grassland", "Marsh"):
                continue
            h = heights[i][j]
            if h <= settings.sea_level + 5.0 or slopes[i][j] > 0.56:
                continue
            tone = climate["tone"][i][j] if climate else 0.0
            temp = climate["temp"][i][j] if climate else 0.5
            snowiness = climate["snow"][i][j] if climate else 0.0
            if biome == "ForestFloor":
                patch = patch_at(ci, cj, x0, y0)
                # Núcleo denso (patch alto) fecha a copa; borda vira clareira.
                probability = density * (0.02 + 0.60 * patch ** 1.5) * clamp(0.65 + tone * 0.8, 0.2, 1.1)
            elif biome == "Grassland":
                patch = patch_at(ci, cj, x0, y0)
                probability = density * 0.03 * (0.15 + 0.85 * patch * patch)
            else:  # Marsh
                patch = 0.0
                probability = density * 0.03
            if rng.random() > probability:
                continue
            x = x0 + rng.uniform(-step * 0.42, step * 0.42)
            y = y0 + rng.uniform(-step * 0.42, step * 0.42)
            if blocked(x, y, i, j):
                continue
            # Jitter pode empurrar a árvore para a água: confere o chão real.
            if sample_terrain(heights, x, y, half, spacing) <= settings.sea_level + 2.5:
                continue
            plant(x, y, i, j, temp, snowiness)
            # Agrupamento: no núcleo da mata, árvores nascem em família —
            # 1-2 satélites perto da mãe fecham os vãos entre copas.
            if biome == "ForestFloor" and patch > 0.55 and rng.random() < 0.45 * density:
                for _ in range(rng.randint(1, 2)):
                    ang = rng.uniform(0.0, math.tau)
                    dist = rng.uniform(3.6, 6.8)
                    sx, sy = x + math.cos(ang) * dist, y + math.sin(ang) * dist
                    si = clamp(int((sx + half) / spacing), 0, n - 1)
                    sj = clamp(int((sy + half) / spacing), 0, n - 1)
                    if heights[si][sj] <= settings.sea_level + 5.0 or blocked(sx, sy, si, sj):
                        continue
                    if sample_terrain(heights, sx, sy, half, spacing) <= settings.sea_level + 2.5:
                        continue
                    plant(sx, sy, si, sj, temp, snowiness, scale_mul=rng.uniform(0.62, 0.92))

    for (cx, cy), (trunks, canopy, tree_count) in sorted(chunks.items()):
        trunk_obj = make_object(f"OW_TreeTrunks_C{cx}_{cy}", trunks.verts, trunks.faces,
                                collection, ["OW_Trunk"], trunks.mats, smooth=True)
        canopy_obj = make_object(f"OW_TreeCanopies_C{cx}_{cy}", canopy.verts, canopy.faces,
                                 collection, CANOPY_MATERIALS, canopy.mats, smooth=True)
        for obj, builder in ((trunk_obj, trunks), (canopy_obj, canopy)):
            if obj:
                _apply_vertex_uvs(obj, builder.uvs)
                obj["world_role"] = "vegetation"
                obj["generated_by"] = GENERATOR_NAME
                obj["tree_count"] = tree_count
                obj["chunk"] = [cx, cy]
    print(f"[Overworld] vegetação: {made} árvores, {details} detalhes de sub-bosque")
    return made

def settlement_name(rng, used_names):
    for _ in range(100):
        name = rng.choice(SETTLEMENT_PREFIXES) + rng.choice(SETTLEMENT_SUFFIXES)
        if name not in used_names:
            used_names.add(name)
            return name
    name = "Newstead" + str(len(used_names) + 1)
    used_names.add(name)
    return name


def footprint_min_ground(heights, x, y, rx, ry, half, spacing):
    return min(
        sample_terrain(heights, x, y, half, spacing),
        sample_terrain(heights, x - rx, y - ry, half, spacing),
        sample_terrain(heights, x + rx, y - ry, half, spacing),
        sample_terrain(heights, x + rx, y + ry, half, spacing),
        sample_terrain(heights, x - rx, y + ry, half, spacing),
    )


def footprint_max_ground(heights, x, y, rx, ry, half, spacing):
    return max(
        sample_terrain(heights, x - rx, y - ry, half, spacing),
        sample_terrain(heights, x + rx, y - ry, half, spacing),
        sample_terrain(heights, x + rx, y + ry, half, spacing),
        sample_terrain(heights, x - rx, y + ry, half, spacing),
    )


def stamp_common_metadata(obj, settings, x, y, z, half):
    obj["world_x"] = float(x)
    obj["world_y"] = float(y)
    obj["world_z"] = float(z)
    obj["region"] = region_name(x, y, half)
    obj["schema_version"] = METADATA_SCHEMA_VERSION
    obj["generator_version"] = GENERATOR_VERSION
    obj["godot_import_hint"] = GODOT_MARKER_HINT


def _settlement_axes(angle):
    return (math.cos(angle), math.sin(angle)), (-math.sin(angle), math.cos(angle))


def _lot_ground(heights, lot, settings, half, spacing, river_dist):
    """Sample the rotated footprint, not its unrotated bounding box."""
    right, back = _settlement_axes(lot["angle"])
    values = []
    for u in (-0.5, 0.0, 0.5):
        for v in (-0.5, 0.0, 0.5):
            x = lot["x"] + right[0] * u * lot["width"] + back[0] * v * lot["depth"]
            y = lot["y"] + right[1] * u * lot["width"] + back[1] * v * lot["depth"]
            if max(abs(x), abs(y)) > half - 2.0:
                return None
            h = sample_terrain(heights, x, y, half, spacing)
            if h <= settings.sea_level + 2.0:
                return None
            if river_dist is not None and settings.generate_rivers:
                if sample_grid(river_dist, x, y, half, spacing) < settings.river_width * 1.05 + 2.0:
                    return None
            values.append(h)
    if max(values) - min(values) > 2.8:
        return None
    return min(values), max(values)


def _lots_overlap(a, b):
    # Separating axis test including roof overhangs and a pedestrian gap.
    axes_a, axes_b = _settlement_axes(a["angle"]), _settlement_axes(b["angle"])
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    for ux, uy in axes_a + axes_b:
        ra = sum(abs(ux * ax + uy * ay) * size for (ax, ay), size in
                 zip(axes_a, (a["width"] * 0.5 + 1.1, a["depth"] * 0.5 + 1.1)))
        rb = sum(abs(ux * ax + uy * ay) * size for (ax, ay), size in
                 zip(axes_b, (b["width"] * 0.5 + 1.1, b["depth"] * 0.5 + 1.1)))
        if abs(dx * ux + dy * uy) >= ra + rb:
            return False
    return True


def _road_hits_lot(lot, a, b, clearance):
    # Segment vs expanded oriented rectangle; catches roads crossing a roof edge.
    right, back = _settlement_axes(lot["angle"])
    def local(p):
        dx, dy = p[0] - lot["x"], p[1] - lot["y"]
        return dx * right[0] + dy * right[1], dx * back[0] + dy * back[1]
    a, b = local(a), local(b)
    lo, hi = 0.0, 1.0
    for axis, extent in enumerate((lot["width"] * 0.5 + clearance,
                                   lot["depth"] * 0.5 + clearance)):
        delta = b[axis] - a[axis]
        if abs(delta) < 1e-10:
            if abs(a[axis]) > extent:
                return False
        else:
            t0, t1 = sorted(((-extent - a[axis]) / delta, (extent - a[axis]) / delta))
            lo, hi = max(lo, t0), min(hi, t1)
            if lo > hi:
                return False
    return True


def _choose_archetype(kind, rank, road_count, rng):
    """Função do assentamento: depende da posição na hierarquia e das estradas que o cruzam."""
    if rank == 0 or kind == "city":
        return "urban_core"
    roll = rng.random()
    if kind == "town":
        return "frontier_town" if road_count >= 2 or roll < 0.5 else "production_village"
    if kind == "village":
        if roll < 0.14:
            return "ruin"
        return "roadside_post" if road_count >= 2 and roll < 0.55 else "production_village"
    if roll < 0.2:
        return "ruin"
    return "roadside_post" if road_count >= 1 else "production_village"


# Distância mínima entre construções do mesmo tipo (centro a centro, em metros).
ROLE_SPACING = {"barn": 18.0, "stable": 12.0, "mill": 30.0, "lookout": 25.0, "depot": 12.0,
                "shelter": 14.0, "well": 10.0, "shop": 8.0, "workshop": 9.0, "infirmary": 14.0,
                "inn": 16.0, "guard_post": 20.0, "temple": 20.0, "town_hall": 20.0, "library": 20.0}
# Quantidade máxima de cada tipo por função de povoação.
ROLE_LIMITS = {
    "urban_core": {"town_hall": 1, "temple": 1, "library": 1, "inn": 2, "infirmary": 2, "depot": 3,
                   "stable": 2, "shop": 6, "workshop": 4},
    "frontier_town": {"guard_post": 1, "lookout": 3, "depot": 3, "shelter": 2, "stable": 3, "inn": 1, "infirmary": 1},
    "production_village": {"temple": 1, "mill": 1, "barn": 4, "stable": 2, "well": 2, "shop": 2, "workshop": 2},
    "roadside_post": {"inn": 1, "lookout": 2, "depot": 1, "stable": 2, "well": 1, "shelter": 1, "workshop": 1},
}
# Zonas radiais (fração do raio do assentamento): cada zona lista os tipos preferidos, em ordem.
ZONE_PREFERENCE = {
    "urban_core": [
        (0.35, ["town_hall", "temple", "library", "inn", "infirmary", "shop", "workshop", "house"]),
        (0.7, ["inn", "shop", "house", "workshop", "infirmary", "house", "depot"]),
        (1.01, ["house", "workshop", "depot", "stable", "house"]),
    ],
    "frontier_town": [
        (0.35, ["guard_post", "inn", "infirmary", "shop", "house"]),
        (0.7, ["house", "shelter", "workshop", "stable", "house", "shop", "depot"]),
        (1.01, ["lookout", "depot", "shelter", "stable", "house"]),
    ],
    "production_village": [
        (0.35, ["temple", "shop", "workshop", "well", "house", "house"]),
        (0.7, ["house", "well", "house", "workshop", "house", "shop"]),
        (1.01, ["mill", "barn", "stable", "barn", "barn", "house"]),
    ],
    "roadside_post": [
        (0.35, ["inn", "well", "shelter", "house"]),
        (0.7, ["stable", "workshop", "house", "depot", "house"]),
        (1.01, ["lookout", "depot", "stable", "house", "house"]),
    ],
}


def _zoned_role(archetype, ratio, lot, lots):
    """Papel do lote pela zona radial, respeitando limites e distância mínima entre tipos iguais."""
    if archetype == "ruin":
        return "ruin"
    zones = ZONE_PREFERENCE.get(archetype)
    if zones is None:
        return "house"
    prefs = next(p for limit, p in zones if ratio < limit)
    counts = {}
    for other in lots:
        counts[other["role"]] = counts.get(other["role"], 0) + 1
    limits = ROLE_LIMITS.get(archetype, {})
    for role in prefs:
        if role in limits and counts.get(role, 0) >= limits[role]:
            continue
        spacing = ROLE_SPACING.get(role, 0.0)
        if spacing and any(other["role"] == role and
                           math.hypot(other["x"] - lot["x"], other["y"] - lot["y"]) < spacing
                           for other in lots):
            continue
        return role
    return "house"


def _plan_farm_fields(layout, site, heights, settings, half, spacing, river_dist, segments, rng):
    """Um campo cultivado junto a cada celeiro ou moinho: a fazenda se lê como conjunto."""
    if layout.get("archetype") != "production_village":
        return []
    fields = []
    for lot in layout["lots"]:
        if lot["role"] not in ("barn", "mill"):
            continue
        fw, fd = rng.uniform(15.0, 20.0), rng.uniform(13.0, 17.0)
        ax, ay = math.sin(lot["angle"]), -math.cos(lot["angle"])   # frente do celeiro
        rx, ry = math.cos(lot["angle"]), math.sin(lot["angle"])    # lado direito do celeiro
        # A frente costuma dar para a rua; tenta costas e depois os lados.
        options = [(ax, ay, lot["depth"] * 0.5 + 4.0 + fd * 0.5, fw, fd),
                   (-ax, -ay, lot["depth"] * 0.5 + 4.0 + fd * 0.5, fw, fd),
                   (rx, ry, lot["width"] * 0.5 + 4.0 + fw * 0.5, fw, fd),
                   (-rx, -ry, lot["width"] * 0.5 + 4.0 + fw * 0.5, fw, fd)]
        for dx, dy, dist, w_, d_ in options:
            field = {"x": lot["x"] + dx * dist, "y": lot["y"] + dy * dist,
                     "width": w_, "depth": d_, "angle": lot["angle"], "role": "field"}
            if math.hypot(field["x"] - site[2], field["y"] - site[3]) > layout["radius"] * 1.6:
                continue
            ground = _lot_ground(heights, field, settings, half, spacing, river_dist)
            if ground is None or ground[1] - ground[0] > 1.6:
                continue
            if any(_lots_overlap(field, other) for other in layout["lots"] + fields):
                continue
            if any(_road_hits_lot(field, a, b, settings.road_width * 0.5 + 1.5) for a, b in segments):
                continue
            field["ground"] = ground
            fields.append(field)
            break
    return fields


def _wall_radius_at(layout, angle):
    """Contorno da muralha: a base circular é empurrada para fora em alguns trechos (nunca para dentro)."""
    phi, psi, amp = layout.get("wall_shape", (0.0, 0.0, 0.0))
    base = layout["wall_radius"]
    bulge = 0.5 + 0.5 * (0.6 * math.sin(3.0 * angle + phi) + 0.4 * math.sin(5.0 * angle + psi))
    return base * (1.0 + amp * bulge)


def _street_lane(center, heading, extent, rng, safe, heights, half, spacing, step=3.0):
    """Rua curva: oscila de leve e tende a acompanhar as curvas de nível em vez de cortar a encosta."""
    pts = [center]
    p = center
    ang = heading
    phase = rng.uniform(0.0, math.tau)
    travelled = 0.0
    while travelled < extent:
        wob = 0.22 * math.sin(travelled * 0.05 + phase) + 0.10 * math.sin(travelled * 0.13 + phase * 2.3)
        gx = (sample_terrain(heights, p[0] + 3, p[1], half, spacing)
              - sample_terrain(heights, p[0] - 3, p[1], half, spacing)) / 6.0
        gy = (sample_terrain(heights, p[0], p[1] + 3, half, spacing)
              - sample_terrain(heights, p[0], p[1] - 3, half, spacing)) / 6.0
        g = math.hypot(gx, gy)
        turn = math.atan2(math.sin(heading + wob - ang), math.cos(heading + wob - ang)) * 0.35
        if g > 0.04:
            ca = math.atan2(gx, -gy)  # direção da curva de nível (perpendicular ao declive)
            ca_diff = math.atan2(math.sin(ca - ang), math.cos(ca - ang))
            if abs(ca_diff) > math.pi * 0.5:
                ca_diff = math.atan2(math.sin(ca + math.pi - ang), math.cos(ca + math.pi - ang))
            turn += ca_diff * min(0.35, g * 2.0)
        ang = ang + turn
        here = sample_terrain(heights, p[0], p[1], half, spacing)
        chosen = None
        for off in (0.0, 0.35, -0.35, 0.7, -0.7, 1.1, -1.1, 1.6, -1.6):
            a2 = ang + off
            q = (p[0] + step * math.cos(a2), p[1] + step * math.sin(a2))
            if not safe(q):
                continue
            if abs(sample_terrain(heights, q[0], q[1], half, spacing) - here) > step * 0.7:
                continue
            chosen = (a2, q)
            break
        if chosen is None:
            break
        ang, p = chosen
        pts.append(p)
        travelled += step
    return pts


def plan_settlement_layouts(settlements, roads, heights, settings, half, spacing, river_dist):
    """Ruas orgânicas (curvas, seguem o terreno, com vielas sem saída) e lotes irregulares ao longo delas.

    Ruas internas existem mesmo quando as ligações entre assentamentos estão desligadas.
    Todos os caminhos entram no pipeline de pintura e exportação do terreno.
    """
    local_roads = []
    ranked = sorted(range(len(settlements)), key=lambda k: -settlements[k][7].get("score", 0.0))
    rank_of = {idx: rank for rank, idx in enumerate(ranked)}
    for idx, site in enumerate(settlements):
        x, y = site[2:4]
        rng = random.Random(settings.seed ^ (idx * 7919) ^ 0x43495459)
        rank = rank_of[idx]
        if rank == 0:
            kind, target, desired = "city", rng.randint(85, 110), 140.0
        elif rank < max(2, len(settlements) // 3):
            kind, target, desired = "town", rng.randint(52, 78), 104.0
        elif rank % 3 != 2:
            kind, target, desired = "village", rng.randint(24, 38), 72.0
        else:
            kind, target, desired = "hamlet", rng.randint(9, 15), 44.0
        neighbour = min((math.hypot(x - s[2], y - s[3]) for k, s in enumerate(settlements)
                         if k != idx), default=desired * 3)
        radius = min(desired, neighbour * 0.43, half - max(abs(x), abs(y)) - 12.0)
        radius = max(20.0, radius)
        # Respect carrying capacity on cramped maps instead of overlapping neighbours.
        target = max(6, round(target * min(1.0, (radius / desired) ** 2)))
        approaches = [r for r in roads if r["a"] == idx or r["b"] == idx]
        archetype = _choose_archetype(kind, rank, len(approaches), rng)
        angle = rng.uniform(0.0, math.pi)
        if approaches:
            path = approaches[0]["points"]
            path = path if approaches[0]["a"] == idx else list(reversed(path))
            q = next((p for p in path if math.hypot(p[0] - x, p[1] - y) > 15.0), path[-1])
            angle = math.atan2(q[1] - y, q[0] - x)
        def safe(p):
            if max(abs(p[0]), abs(p[1])) > half - 3:
                return False
            if sample_terrain(heights, *p, half, spacing) <= settings.sea_level + 3:
                return False
            if settings.generate_rivers and sample_grid(river_dist, *p, half, spacing) < settings.river_width * 1.2 + 3:
                return False
            return True
        streets = []
        if safe((x, y)):
            lanes = 6 if kind == "city" else 5 if kind == "town" else 4 if kind == "village" else 2
            base_headings = [angle + k * math.tau / lanes + rng.uniform(-0.25, 0.25) for k in range(lanes)]
            if approaches:
                base_headings[0] = angle  # a primeira rua segue a estrada que chega
            extent = (radius - 7.0)
            lanes_pts = []
            for heading in base_headings:
                pts = _street_lane((x, y), heading, extent * rng.uniform(0.9, 1.0), rng, safe,
                                   heights, half, spacing)
                if polyline_length(pts) >= 12:
                    lanes_pts.append(pts)
                    streets.append({"a": idx, "b": idx, "points": pts,
                                    "length": polyline_length(pts), "fallback": False,
                                    "internal": True, "settlement_index": idx})
            # Vielas sem saída que saem das ruas principais, sem padrão de grade.
            for pts in list(lanes_pts):
                walked, next_at = 0.0, rng.uniform(14.0, 22.0)
                for a, b in zip(pts[:-1], pts[1:]):
                    walked += math.hypot(b[0] - a[0], b[1] - a[1])
                    if walked < next_at:
                        continue
                    walked, next_at = 0.0, rng.uniform(14.0, 24.0)
                    if math.hypot(b[0] - x, b[1] - y) > radius - 8.0 or rng.random() < 0.05:
                        continue
                    heading = math.atan2(b[1] - a[1], b[0] - a[0]) + rng.choice((-1.0, 1.0)) * rng.uniform(0.9, 1.4)
                    alley = _street_lane(b, heading, rng.uniform(18.0, 34.0), rng, safe,
                                         heights, half, spacing)
                    if polyline_length(alley) >= 12:
                        streets.append({"a": idx, "b": idx, "points": alley,
                                        "length": polyline_length(alley), "fallback": False,
                                        "internal": True, "settlement_index": idx})
        local_roads.extend(streets)
        # Portões: onde cada estrada que chega cruza o anel da muralha.
        gates = []
        for road in approaches:
            pts = road["points"] if road["a"] == idx else list(reversed(road["points"]))
            far = next((p for p in pts if math.hypot(p[0] - x, p[1] - y) > radius + 4.0), None)
            if far is not None:
                gates.append(math.atan2(far[1] - y, far[0] - x))
        wall_shape = (rng.uniform(0.0, math.tau), rng.uniform(0.0, math.tau),
                      0.10 if kind in ("city", "town") else 0.06)
        site[7]["layout"] = {"kind": kind, "archetype": archetype, "target": target, "radius": radius,
                              "angle": angle, "streets": streets, "lots": [],
                              "gates": gates, "wall_radius": radius + 4.0, "wall_shape": wall_shape}
    all_roads = roads + local_roads
    for idx, site in enumerate(settlements):
        layout = site[7]["layout"]
        rng = random.Random(settings.seed ^ (idx * 7919) ^ 0x4C4F5453)
        nearby = [r for r in all_roads if any(math.hypot(p[0] - site[2], p[1] - site[3]) <
                  layout["radius"] + 30 for p in r["points"])]
        segments = [(a, b) for r in nearby for a, b in zip(r["points"], r["points"][1:])]
        candidates = []
        for street_id, road in enumerate(layout["streets"]):
            points = resample_polyline(road["points"], 0.5)
            if len(points) < 2:
                continue
            cum = [0.0]
            for a, b in zip(points[:-1], points[1:]):
                cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
            total = cum[-1]
            for side in (-1, 1):
                # Fachadas em sequência ao longo da rua: lotes vizinhos nunca se sobrepõem.
                pos, k = 0.0, 0
                while pos < total - 2.0:
                    width, depth = rng.uniform(5.0, 8.5), rng.uniform(5.0, 8.0)
                    mid = pos + width * 0.5
                    while k < len(cum) - 2 and cum[k + 1] < mid:
                        k += 1
                    a, b = points[k], points[k + 1]
                    seg = max(1e-6, cum[k + 1] - cum[k])
                    t = min(1.0, max(0.0, (mid - cum[k]) / seg))
                    px, py = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
                    tx, ty = (b[0] - a[0]) / seg, (b[1] - a[1]) / seg
                    nx, ny = -ty, tx
                    if rng.random() < 0.04:  # lacunas naturais, nem toda fachada tem casa
                        pos += width + 1.0
                        continue
                    setback = rng.uniform(-0.4, 0.6)
                    offset = settings.road_width * 0.5 + 3.3 + depth * 0.5 + setback
                    bx, by = px + nx * side * offset, py + ny * side * offset
                    pos += width + rng.uniform(0.0, 0.6)
                    if math.hypot(bx - site[2], by - site[3]) < 9.0:  # praça no centro
                        continue
                    if math.hypot(bx - site[2], by - site[3]) + math.hypot(width, depth) * 0.5 > layout["radius"]:
                        continue
                    lot = {"x": bx, "y": by, "width": width, "depth": depth,
                           "angle": math.atan2(-ny * side, -nx * side) + math.pi * 0.5 + rng.uniform(-0.05, 0.05),
                           "street_point": (px, py), "street_id": street_id,
                           "floors": 1, "role": "house"}
                    if _lot_ground(heights, lot, settings, half, spacing, river_dist) is None:
                        continue
                    if any(_road_hits_lot(lot, a2, b2, settings.road_width * 0.5 + 0.4) for a2, b2 in segments):
                        continue
                    candidates.append(lot)
        # Populate the civic centre first and leave looser outskirts, not a random disk.
        candidates.sort(key=lambda p: math.hypot(p["x"] - site[2], p["y"] - site[3]) + rng.uniform(0, 10))
        for lot in candidates:
            if len(layout["lots"]) >= layout["target"]:
                break
            if any(_lots_overlap(lot, other) for other in layout["lots"]):
                continue
            ratio = math.hypot(lot["x"] - site[2], lot["y"] - site[3]) / layout["radius"]
            lot["role"] = _zoned_role(layout["archetype"], ratio, lot, layout["lots"])
            lot["floors"] = 2 if lot["role"] in ("town_hall", "inn", "temple", "library") or (
                layout["kind"] in ("city", "town") and rng.random() < 0.65) else 1
            if lot["role"] in ("mill", "lookout", "well", "barn", "stable", "depot", "ruin"):
                lot["floors"] = 1
            lot["style"] = rng.randrange(5)
            lot["roof_style"] = rng.randrange(3) if layout["kind"] in ("city", "town") else rng.choice((0, 0, 1))
            if lot["role"] in ("guard_post", "depot"):
                lot["style"] = 4  # pedra clara nas construções defensivas
            layout["lots"].append(lot)
        layout["fields"] = _plan_farm_fields(layout, site, heights, settings, half, spacing,
                                             river_dist, segments, rng)
        # An unsuitable site must not be labelled a large city with four houses.
        actual = len(layout["lots"])
        layout["kind"] = ("city" if actual >= 50 else "town" if actual >= 30 else
                          "village" if actual >= 14 else "hamlet")
    return local_roads


def _add_wall_lantern(verts, faces, mats, x, wall_y, z, facing, lanterns):
    """Suporte de ferro, lanterna de vidro emissivo e tampa, presos à parede (facing: -1 frente, +1 fundo)."""
    reach = wall_y + facing * 0.5
    add_box_geometry(verts, faces, mats, x, wall_y + facing * 0.25, z + 0.19, 0.1, 0.5, 0.08, 8)
    # v0.13: vidro emissivo como dois quads cruzados (8 vértices) em vez de caixa.
    glow_facing = "-y" if facing < 0 else "+y"
    add_plane_geometry(verts, faces, mats, x, reach, z - 0.08, 0.24, 0.34,
                       glow_facing, LANTERN_MAT_INDEX)
    add_plane_geometry(verts, faces, mats, x, reach, z - 0.08, 0.24, 0.34,
                       "+x", LANTERN_MAT_INDEX)
    add_box_geometry(verts, faces, mats, x, reach, z + 0.12, 0.3, 0.3, 0.06, 8)
    lanterns.append((x, reach, z - 0.08))


def _build_tower(verts, faces, mats, lot, low, role):
    """Torre de vigia (plataforma e guarda-corpo) ou moinho (corpo alto com pás)."""
    base = low - 0.25
    size, height = (3.6, 6.5) if role == "mill" else (3.0, 8.5)
    top = base + height
    front = -size * 0.5
    add_box_geometry(verts, faces, mats, 0, 0, base, size, size, height, 9)
    add_box_geometry(verts, faces, mats, 0, front - 0.04, base, 1.0, 0.12, 2.1, 10)
    lanterns = []
    for sign in (-1, 1):
        _add_wall_lantern(verts, faces, mats, sign * 0.85, front, base + 2.6, -1, lanterns)
    if role == "mill":
        axle_y, axle_z = front - 0.6, top - 1.6
        add_box_geometry(verts, faces, mats, 0, axle_y, axle_z - 3.2, 0.25, 0.12, 6.4, 8)
        add_box_geometry(verts, faces, mats, 0, axle_y, axle_z - 0.125, 6.4, 0.12, 0.25, 8)
        add_cone_geometry(verts, faces, mats, 0, 0, top, size * 0.62, 0, 1.8, 4, 6, math.pi / 4)
    else:
        add_box_geometry(verts, faces, mats, 0, 0, top, size + 0.6, size + 0.6, 0.25, 8)
        half_p = (size + 0.6) * 0.5 - 0.06
        for sx in (-1, 1):
            for sy in (-1, 1):
                add_box_geometry(verts, faces, mats, sx * half_p, sy * half_p, top + 0.25, 0.12, 0.12, 0.9, 8)
        add_cone_geometry(verts, faces, mats, 0, 0, top + 1.15, size * 0.72, 0, 2.2, 4, 6, math.pi / 4)
    return lanterns


def _build_well(verts, faces, mats, low):
    """Poço de pedra com dois postes e cobertura de palha."""
    base = low - 0.25
    outer, t, h = 1.9, 0.35, 1.1
    add_box_geometry(verts, faces, mats, 0, -outer * 0.5 + t * 0.5, base, outer, t, h, 9)
    add_box_geometry(verts, faces, mats, 0, outer * 0.5 - t * 0.5, base, outer, t, h, 9)
    add_box_geometry(verts, faces, mats, -outer * 0.5 + t * 0.5, 0, base, t, outer - 2 * t, h, 9)
    add_box_geometry(verts, faces, mats, outer * 0.5 - t * 0.5, 0, base, t, outer - 2 * t, h, 9)
    for sx in (-1, 1):
        add_box_geometry(verts, faces, mats, sx * (outer * 0.5 - t * 0.5), 0, base + h, 0.14, 0.14, 1.6, 8)
    add_cone_geometry(verts, faces, mats, 0, 0, base + h + 1.4, 1.35, 0, 0.9, 4, 5, math.pi / 4)


def _build_ruin(verts, faces, mats, lot, low, high, rng):
    """Casa arruinada: paredes de pedra com trechos caídos, sem telhado, e entulho."""
    w, d = lot["width"], lot["depth"]
    base = low - 0.25
    t = 0.5
    stone = rng.choice((4, 9))
    walls = [("x", 0.0, -d * 0.5, w), ("x", 0.0, d * 0.5, w),
             ("y", -w * 0.5, 0.0, d), ("y", w * 0.5, 0.0, d)]
    for axis, cx, cy, length in walls:
        pieces = 3
        seg = length / pieces
        for k in range(pieces):
            if rng.random() < 0.35:
                continue
            offset = -length * 0.5 + seg * (k + 0.5)
            height = rng.uniform(0.8, 3.0) * lot["floors"]
            if axis == "x":
                add_box_geometry(verts, faces, mats, cx + offset, cy, base, seg * 0.96, t, height, stone)
            else:
                add_box_geometry(verts, faces, mats, cx, cy + offset, base, t, seg * 0.96, height, stone)
    for _ in range(rng.randint(3, 6)):
        rx, ry = rng.uniform(-w * 0.4, w * 0.4), rng.uniform(-d * 0.4, d * 0.4)
        add_box_geometry(verts, faces, mats, rx, ry, base, rng.uniform(0.6, 1.4),
                         rng.uniform(0.6, 1.2), rng.uniform(0.25, 0.6), 9)


def _finalize_building(collection, lot, names, verts, faces, mats, stable_id, number, settings, half,
                       floor, lanterns):
    # v0.13: dois slots só — atlas (tudo que não emite luz) e lanterna emissiva.
    # Os índices originais de `mats` continuam valendo para escolher a célula.
    slot_mats = [1 if m == LANTERN_MAT_INDEX else 0 for m in mats]
    obj = make_object(f"{stable_id}_Building_{number:03d}_{lot['role']}", verts, faces, collection,
                      [BUILDING_ATLAS_NAME, "OW_LanternGlow"], slot_mats)
    if obj is None:
        return None
    # make_object grava material_index a partir de slot_mats; para o UV precisamos
    # do índice original por face, então ele é restaurado só durante a projeção.
    for poly, original in zip(obj.data.polygons, mats):
        poly.material_index = original
    atlas_cells = {k: (BUILDING_ATLAS_MATERIALS.index(n) % BUILDING_ATLAS_COLS,
                       BUILDING_ATLAS_MATERIALS.index(n) // BUILDING_ATLAS_COLS)
                   for k, n in enumerate(names) if n in BUILDING_ATLAS_MATERIALS}
    assign_projected_uvs(obj, {k: BUILDING_TEXTURE_SPECS.get(n, ("", 3.0))[1]
                               for k, n in enumerate(names)}, "BuildingUV",
                         atlas_cells=atlas_cells)
    for poly, slot in zip(obj.data.polygons, slot_mats):
        poly.material_index = slot
    obj.location = (lot["x"], lot["y"], 0)
    obj.rotation_euler.z = lot["angle"]
    obj["world_role"] = "settlement_geometry"
    obj["settlement_id"] = stable_id
    obj["building_role"] = lot["role"]
    obj["floors"] = lot["floors"]
    obj["front_direction"] = [math.sin(lot["angle"]), -math.cos(lot["angle"]), 0.0]
    obj["street_point"] = list(lot["street_point"])
    obj["street_id"] = lot["street_id"]
    obj["footprint_width"] = lot["width"]
    obj["footprint_depth"] = lot["depth"]
    obj["building_texture_mode"] = "building_atlas_v13_plus_emissive_lantern"
    # Posições locais das lanternas: a engine pode criar OmniLight nelas à noite.
    obj["night_lanterns_json"] = json.dumps([[round(x, 3), round(y, 3), round(z, 3)] for x, y, z in lanterns])
    obj["night_lantern_count"] = len(lanterns)
    stamp_common_metadata(obj, settings, lot["x"], lot["y"], floor, half)
    return obj


def _add_segment_box(verts, faces, mats, p0, p1, thickness, z0, z1, mat_index):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return
    nx, ny = -dy / length * thickness * 0.5, dx / length * thickness * 0.5
    base = [(p0[0] - nx, p0[1] - ny), (p1[0] - nx, p1[1] - ny),
            (p1[0] + nx, p1[1] + ny), (p0[0] + nx, p0[1] + ny)]
    start = len(verts)
    verts.extend([(x, y, z0) for x, y in base] + [(x, y, z1) for x, y in base])
    faces.extend([
        (start + 0, start + 3, start + 2, start + 1),
        (start + 4, start + 5, start + 6, start + 7),
        (start + 0, start + 1, start + 5, start + 4),
        (start + 1, start + 2, start + 6, start + 5),
        (start + 2, start + 3, start + 7, start + 6),
        (start + 3, start + 0, start + 4, start + 7),
    ])
    mats.extend([mat_index] * 6)


def create_settlement_fields(collection, stable_id, layout):
    """Campos arados com linhas de cultivo e cerca de madeira, alinhados ao celeiro que os serve."""
    objs = []
    for number, field in enumerate(layout.get("fields", []), 1):
        w, d = field["width"], field["depth"]
        low, high = field["ground"]
        verts, faces, mats = [], [], []
        add_box_geometry(verts, faces, mats, 0, 0, -0.12, w, d, 0.12, 0)
        rows = int((w - 0.6) / 1.5) + 1
        for r in range(rows):
            rx = -w * 0.5 + 0.3 + r * 1.5
            add_box_geometry(verts, faces, mats, rx, 0, 0, 0.5, d * 0.9, 0.22, 1)
        for cx, cy, sw, sd in ((0, -d * 0.5, w, 0.12), (0, d * 0.5, w, 0.12),
                               (-w * 0.5, 0, 0.12, d), (w * 0.5, 0, 0.12, d)):
            add_box_geometry(verts, faces, mats, cx, cy, 0, sw, sd, 0.9, 2)
        obj = make_object(f"{stable_id}_Field_{number:02d}", verts, faces, collection,
                          ["OW_Tilled", "OW_Crop", "OW_Wood"], mats)
        if obj is None:
            continue
        assign_projected_uvs(obj, {2: 3.0}, "SurfaceUV")
        obj.location = (field["x"], field["y"], (low + high) * 0.5)
        obj.rotation_euler.z = field["angle"]
        obj["world_role"] = "farm_field"
        obj["settlement_id"] = stable_id
        obj["field_width"] = w
        obj["field_depth"] = d
        objs.append(obj)
    return objs


def create_settlement_walls(collection, stable_id, layout, cx, cy, heights, settings, half, spacing):
    """Muralha de pedra (centro urbano) ou paliçada (cidade de fronteira), com portões nas estradas."""
    style = WALLED_ARCHETYPES.get(layout.get("archetype"))
    if style is None:
        return None
    wall_kind, height = style
    radius = layout["wall_radius"]
    gates = layout.get("gates", [])
    stone = wall_kind == "stone"
    # v0.13.1: muralha mais grossa — a de 1,2 m sumia em vista rasante.
    thickness = 1.7 if stone else 0.8
    material = "OW_Stone" if stone else "OW_Wood"
    verts, faces, mats = [], [], []
    steps = max(24, int(math.tau * radius * 1.1 / 3.0))

    def near_gate(angle):
        for g in gates:
            diff = math.atan2(math.sin(angle - g), math.cos(angle - g))
            if abs(diff) < WALL_GATE_HALF_WIDTH / radius:
                return True
        return False

    def point(angle):
        r = _wall_radius_at(layout, angle)
        return (cx + r * math.cos(angle), cy + r * math.sin(angle))

    for s in range(steps):
        a0, a1 = math.tau * s / steps, math.tau * (s + 1) / steps
        if near_gate((a0 + a1) * 0.5):
            continue
        p0, p1 = point(a0), point(a1)
        if max(abs(p0[0]), abs(p0[1]), abs(p1[0]), abs(p1[1])) > half - 3:
            continue
        h0 = sample_terrain(heights, p0[0], p0[1], half, spacing)
        h1 = sample_terrain(heights, p1[0], p1[1], half, spacing)
        if min(h0, h1) <= settings.sea_level + 2.0:
            continue
        _add_segment_box(verts, faces, mats, p0, p1, thickness,
                         min(h0, h1) - 0.5, max(h0, h1) + height, 0)
        # Ameias: blocos alternados no topo, legíveis de longe e de lado.
        if stone and s % 2 == 0:
            top = max(h0, h1) + height
            q0 = (p0[0] + (p1[0] - p0[0]) * 0.22, p0[1] + (p1[1] - p0[1]) * 0.22)
            q1 = (p0[0] + (p1[0] - p0[0]) * 0.78, p0[1] + (p1[1] - p0[1]) * 0.78)
            _add_segment_box(verts, faces, mats, q0, q1, thickness * 0.92, top, top + 0.85, 0)
    if not verts:
        return None
    # v0.13.1: origem no centro da cidade (vértices relativos). Antes a malha
    # nascia com vértices em coordenadas do mundo e origem em (0,0,0): o Godot
    # media distância/culling a partir da origem do mundo e a muralha sumia
    # conforme a posição/ângulo da câmera.
    verts = [(vx - cx, vy - cy, vz) for vx, vy, vz in verts]
    obj = make_object(f"{stable_id}_Walls_{wall_kind}", verts, faces, collection, [material])
    if obj is not None:
        obj.location = (cx, cy, 0.0)
    if obj is None:
        return None
    assign_projected_uvs(obj, {0: BUILDING_TEXTURE_SPECS[material][1]}, "WallUV")
    obj["world_role"] = "settlement_geometry"
    obj["settlement_id"] = stable_id
    obj["wall_type"] = "stone_wall" if stone else "palisade"
    obj["gate_angles_json"] = json.dumps([round(g, 4) for g in gates])
    stamp_common_metadata(obj, settings, cx, cy, 0, half)
    return obj


def create_detailed_building(collection, lot, ground, stable_id, number, settings, half):
    """Front is local -Y; rotate the complete mesh, including doors and steps."""
    verts, faces, mats = [], [], []
    names = ["OW_PlasterIvory", "OW_PlasterOchre", "OW_PlasterRose", "OW_TimberPlaster",
             "OW_StoneLight", "OW_RoofThatch", "OW_RoofTile", "OW_RoofSlate",
             "OW_Wood", "OW_Stone", "OW_EntranceDark", "OW_WindowGlass", "OW_LanternGlow"]
    assert names.index("OW_LanternGlow") == LANTERN_MAT_INDEX
    lanterns = []
    if lot["role"] in TOWER_ROLES or lot["role"] == "well" or lot["role"] == "ruin":
        low, high = ground
        floor = high + 0.2
        if lot["role"] in TOWER_ROLES:
            lanterns = _build_tower(verts, faces, mats, lot, low, lot["role"])
        elif lot["role"] == "well":
            _build_well(verts, faces, mats, low)
        else:
            _build_ruin(verts, faces, mats, lot, low, high,
                        random.Random(f"{stable_id}:{number}:ruin"))
        return _finalize_building(collection, lot, names, verts, faces, mats, stable_id, number,
                                  settings, half, floor, lanterns)
    def box(x, y, z, w, d, h, material):
        add_box_geometry(verts, faces, mats, x, y, z, w, d, h, material)
    w, d = lot["width"], lot["depth"]
    low, high = ground
    base = low - 0.25
    floor = high + 0.2
    eave = floor + lot["floors"] * 3.2
    box(0, 0, base, w + 0.3, d + 0.3, floor - base + 0.25, 9)
    box(0, 0, floor, w, d, eave - floor, lot["style"])
    # Visible timber frame, floor courses, eaves and ridge cap.
    for xx in (-w * 0.5, w * 0.5):
        for yy in (-d * 0.5, d * 0.5):
            box(xx, yy, floor, 0.23, 0.23, eave - floor, 8)
    for level in range(lot["floors"] + 1):
        zz = floor + level * 3.2
        for yy in (-d * 0.5 - 0.04, d * 0.5 + 0.04):
            box(0, yy, zz, w + 0.22, 0.18, 0.18, 8)
    roof_h = 2.3 + (0.35 if lot["floors"] > 1 else 0)
    x0, x1, y0, y1 = -w * 0.5 - 0.55, w * 0.5 + 0.55, -d * 0.5 - 0.6, d * 0.5 + 0.6
    start = len(verts)
    verts.extend([(x0, y0, eave), (x1, y0, eave), (x1, y1, eave), (x0, y1, eave),
                  (x0, 0, eave + roof_h), (x1, 0, eave + roof_h)])
    faces.extend([tuple(start + v for v in f) for f in ((0, 1, 5, 4), (3, 4, 5, 2), (0, 4, 3), (1, 2, 5))])
    mats.extend([5 + lot["roof_style"], 5 + lot["roof_style"], lot["style"], lot["style"]])
    box(0, 0, eave + roof_h - 0.06, w + 1.25, 0.23, 0.17, 8)
    box(w * 0.29, d * 0.16, eave - 0.5, 0.65, 0.75, roof_h + 1.15, 9)
    box(w * 0.29, d * 0.16, eave + roof_h + 0.55, 0.85, 0.95, 0.18, 4)
    front = -d * 0.5
    # Door inset, jambs, lintel, handle and continuous landing to the ground.
    box(0, front - 0.06, floor, 1.48, 0.13, 2.36, 10)
    box(0, front - 0.14, floor + 0.07, 1.12, 0.12, 2.12, 8)
    for xx in (-0.72, 0.72):
        box(xx, front - 0.19, floor, 0.16, 0.22, 2.38, 4)
    box(0, front - 0.19, floor + 2.28, 1.6, 0.24, 0.2, 4)
    box(0.35, front - 0.23, floor + 1.04, 0.1, 0.09, 0.17, 9)
    for step in range(3):
        box(0, front - 0.42 - step * 0.40, base, 1.9, 0.48,
            max(0.15, floor - base - step * (floor - base) / 3), 9)
    plain = lot["role"] in PLAIN_ROLES
    for level in ([] if plain else range(lot["floors"])):
        zz = floor + 1.08 + level * 3.2
        for sign in (-1, 1):
            xx = sign * w * 0.30
            for yy in (front - 0.08, d * 0.5 + 0.08):
                # v0.13: janela como planos (moldura escura + vidro + travessa)
                # sobre a parede, mantendo só o peitoril como caixa.
                facing = "-y" if yy < 0 else "+y"
                out = -0.02 if yy < 0 else 0.02
                add_plane_geometry(verts, faces, mats, xx, yy, zz, 1.1, 1.3, facing, 10)
                add_plane_geometry(verts, faces, mats, xx, yy + out, zz + 0.1,
                                   0.87, 1.08, facing, 11)
                add_plane_geometry(verts, faces, mats, xx, yy + out * 2, zz + 0.1,
                                   0.08, 1.08, facing, 8)
                box(xx, yy, zz - 0.06, 1.35, 0.42, 0.16, 4)
        # Side windows with sills break up the previously blank gable walls.
        for xx in (-w * 0.5 - 0.09, w * 0.5 + 0.09):
            facing = "-x" if xx < 0 else "+x"
            out = -0.02 if xx < 0 else 0.02
            add_plane_geometry(verts, faces, mats, xx, 0, zz, 1.15, 1.3, facing, 10)
            add_plane_geometry(verts, faces, mats, xx + out, 0, zz + 0.1,
                               0.92, 1.08, facing, 11)
            box(xx, 0, zz - 0.08, 0.4, 1.35, 0.17, 4)
    # Lanternas presas às paredes externas: frente nos cantos; civis também no fundo.
    spots = [(-1, front, -1), (1, front, -1)]
    if lot["role"] in CIVIC_ROLES:
        spots += [(-1, d * 0.5, 1), (1, d * 0.5, 1)]
    for sign, wall_y, facing in spots:
        _add_wall_lantern(verts, faces, mats, sign * (w * 0.5 + 0.1), wall_y, floor + 2.7,
                          facing, lanterns)
    if lot["role"] in ("inn", "shop", "workshop"):
        box(w * 0.36, front - 0.68, floor + 2.6, 0.13, 1.3, 0.13, 8)
        box(w * 0.36, front - 1.05, floor + 1.9, 0.78, 0.15, 0.65, 8)
    return _finalize_building(collection, lot, names, verts, faces, mats, stable_id, number,
                              settings, half, floor, lanterns)


def create_settlements(collection, marker_collection, settlements, heights, settings, half, spacing, rng,
                       river_dist=None, river_label=None, road_hash=None, name_rng=None, records=None):
    used_names = set()
    name_rng = name_rng or rng
    total_buildings = 0
    for idx, site in enumerate(settlements, 1):
        i, j, x, y, _, slope, biome, info = site
        layout = info["layout"]
        name = settlement_name(name_rng, used_names)
        z = sample_terrain(heights, x, y, half, spacing)
        stable_id = f"ow{settings.seed}_settlement_{idx:02d}"
        marker = bpy.data.objects.new(f"Settlement_{idx:02d}_{name}", None)
        marker.empty_display_type = "CUBE"
        marker.empty_display_size = 5.0
        marker.location = (x, y, z + 0.5)
        marker["display_name"] = name
        marker["settlement_type"] = layout["kind"]
        marker["archetype"] = layout.get("archetype", "production_village")
        marker["archetype_label"] = SETTLEMENT_ARCHETYPE_LABELS.get(marker["archetype"], "")
        marker["farm_fields"] = len(layout.get("fields", []))
        marker["biome"] = biome
        marker["world_seed"] = settings.seed
        marker["world_role"] = "settlement_marker"
        marker["grid_i"], marker["grid_j"] = i, j
        marker["stable_id"] = stable_id
        stamp_common_metadata(marker, settings, x, y, z, half)
        rd, cd = info.get("river_dist", float("inf")), info.get("coast_dist", float("inf"))
        marker["distance_to_river"] = float(rd) if math.isfinite(rd) else -1.0
        marker["distance_to_coast"] = float(cd) if math.isfinite(cd) else -1.0
        rid = river_label[i][j] if river_label is not None and math.isfinite(rd) else -1
        marker["nearest_river_id"] = int(rid)
        marker["near_river"] = bool(rd < settings.world_size * 0.03)
        marker["coastal"] = bool(cd < settings.world_size * 0.03)
        marker["placement_score"] = float(info.get("score", 0))
        marker["settlement_radius"] = layout["radius"]
        marker["planned_buildings"] = layout["target"]
        marker["internal_streets"] = len(layout["streets"])
        marker["street_layout_json"] = json.dumps([r["points"] for r in layout["streets"]])
        marker_collection.objects.link(marker)
        child = create_child_collection(collection, f"{idx:02d}_{name}")
        count = 0
        for number, lot in enumerate(layout["lots"], 1):
            ground = _lot_ground(heights, lot, settings, half, spacing, river_dist)
            if ground is None:
                continue
            if create_detailed_building(child, lot, ground, stable_id, number, settings, half):
                count += 1
        create_settlement_walls(child, stable_id, layout, x, y, heights, settings, half, spacing)
        create_settlement_fields(child, stable_id, layout)
        marker["generated_buildings"] = count
        total_buildings += count
        if records is not None:
            records.append({"id": stable_id, "object": str(marker.name), "name": name,
                            "type": layout["kind"], "archetype": marker["archetype"],
                            "x": round(x, 2), "y": round(y, 2),
                            "z": round(z, 2), "biome": biome, "buildings": count,
                            "radius": layout["radius"], "streets": len(layout["streets"]),
                            "river_id": int(rid)})
    return len(settlements), total_buildings


def add_landmark_model(collection, marker_name, poi_type, x, y, z, scale, rng):
    verts, faces, mids = [], [], []
    # Material slots below: stone, light stone, wood, dark entrance, cloth.
    if poi_type == "ruins":
        for px, py, h in [(-2.7, -1.6, 5.0), (2.8, -1.4, 3.6), (-2.5, 2.0, 4.3), (2.4, 2.1, 5.7)]:
            add_box_geometry(verts, faces, mids, x + px * scale, y + py * scale, z,
                             0.9 * scale, 0.9 * scale, h * scale, 0)
        add_box_geometry(verts, faces, mids, x, y - 1.6 * scale, z + 4.3 * scale,
                         6.5 * scale, 0.85 * scale, 0.65 * scale, 1)
    elif poi_type == "dungeon":
        add_box_geometry(verts, faces, mids, x, y + 0.7 * scale, z + 1.9 * scale,
                         3.5 * scale, 0.20 * scale, 3.8 * scale, 3)
        add_box_geometry(verts, faces, mids, x - 2.0 * scale, y, z,
                         0.9 * scale, 2.0 * scale, 4.0 * scale, 0)
        add_box_geometry(verts, faces, mids, x + 2.0 * scale, y, z,
                         0.9 * scale, 2.0 * scale, 4.0 * scale, 0)
        add_box_geometry(verts, faces, mids, x, y, z + 4.0 * scale,
                         5.2 * scale, 2.1 * scale, 0.8 * scale, 1)
        for k in range(4):
            add_box_geometry(verts, faces, mids, x - 1.25 * scale + k * 0.83 * scale, y - 0.1 * scale,
                             z + 0.3 * scale, 0.12 * scale, 0.14 * scale, 2.7 * scale, 2)
    elif poi_type == "shrine":
        add_box_geometry(verts, faces, mids, x, y, z, 4.2 * scale, 3.6 * scale, 0.8 * scale, 1)
        add_box_geometry(verts, faces, mids, x, y, z + 0.8 * scale, 2.2 * scale, 1.8 * scale, 1.0 * scale, 0)
        add_cone_geometry(verts, faces, mids, x, y, z + 1.8 * scale, 0.75 * scale, 0.12 * scale,
                          3.4 * scale, 5, 1, 0.3)
        add_box_geometry(verts, faces, mids, x - 2.7 * scale, y, z, 0.5 * scale, 0.5 * scale, 2.2 * scale, 0)
        add_box_geometry(verts, faces, mids, x + 2.7 * scale, y, z, 0.5 * scale, 0.5 * scale, 2.2 * scale, 0)
    elif poi_type == "watchtower":
        add_box_geometry(verts, faces, mids, x, y, z, 4.0 * scale, 4.0 * scale, 7.0 * scale, 0)
        add_box_geometry(verts, faces, mids, x, y, z + 6.5 * scale, 5.5 * scale, 5.5 * scale, 0.9 * scale, 1)
        add_cone_geometry(verts, faces, mids, x, y, z + 7.3 * scale, 3.6 * scale, 0.1 * scale,
                          3.2 * scale, 4, 2, math.pi / 4)
    elif poi_type == "camp":
        add_cone_geometry(verts, faces, mids, x, y, z, 3.0 * scale, 0.05 * scale,
                          3.4 * scale, 4, 4, math.pi / 4)
        add_cone_geometry(verts, faces, mids, x + 3.5 * scale, y + 0.5 * scale, z,
                          0.15 * scale, 0.10 * scale, 2.5 * scale, 5, 2)
        add_cone_geometry(verts, faces, mids, x - 3.5 * scale, y + 0.5 * scale, z,
                          0.15 * scale, 0.10 * scale, 2.5 * scale, 5, 2)
    elif poi_type == "cave":
        add_box_geometry(verts, faces, mids, x, y + 0.9 * scale, z + 2.1 * scale,
                         3.8 * scale, 0.22 * scale, 4.2 * scale, 3)
        add_cone_geometry(verts, faces, mids, x - 2.3 * scale, y, z, 1.3 * scale, 0.55 * scale,
                          3.2 * scale, 5, 0, 0.2)
        add_cone_geometry(verts, faces, mids, x + 2.3 * scale, y, z, 1.4 * scale, 0.6 * scale,
                          3.6 * scale, 5, 0, 0.7)
        add_box_geometry(verts, faces, mids, x, y + 0.05 * scale, z + 3.6 * scale,
                         3.6 * scale, 0.6 * scale, 0.7 * scale, 0)

    obj = make_object(marker_name, verts, faces, collection,
                      ["OW_Stone", "OW_StoneLight", "OW_Wood", "OW_EntranceDark", "OW_Cloth"], mids)
    if obj:
        obj["world_role"] = "poi_landmark"
        obj["poi_type"] = poi_type
        assign_projected_uvs(obj, {0: 4.8, 1: 4.8, 2: 3.0}, "SurfaceUV")
    return obj


def poi_type_suitability(poi_type, biome, rel_h, slope):
    s = POI_BIOME_AFFINITY.get(poi_type, {}).get(biome, 0.2)
    if poi_type in ("cave", "watchtower", "shrine"):
        s += clamp(rel_h / 90.0, 0.0, 1.0) * 0.8
    if poi_type == "cave":
        s += clamp(slope / 0.5, 0.0, 1.0) * 0.6
    if poi_type in ("camp", "ruins"):
        s += (1.0 - clamp(slope / 0.4, 0.0, 1.0)) * 0.4
    return s


def create_points_of_interest(marker_collection, model_collection, heights, biomes, slopes,
                              settlements, settings, half, spacing, rng,
                              river_dist=None, settlement_records=None, records=None, road_hash=None):
    n = len(heights)
    wanted = settings.poi_count
    if wanted <= 0:
        return 0
    ws = settings.world_size
    river_clear = settings.river_width * 1.2 if settings.generate_rivers else -1.0
    settle_clear = ws * 0.032
    road_keep = settings.road_width * 0.5 + 9.0
    candidates = []
    for i in range(2, n - 2, 2):
        for j in range(2, n - 2, 2):
            h = heights[i][j]
            if h < settings.sea_level + 9.0 or h > settings.sea_level + 115.0:
                continue
            if slopes[i][j] > 0.58:
                continue
            x, y = -half + i * spacing, -half + j * spacing
            if max(abs(x / half), abs(y / half)) > 0.90:
                continue
            if river_dist is not None and river_dist[i][j] < river_clear:
                continue
            if any(math.hypot(x - s[2], y - s[3]) < max(settle_clear, s[7].get("layout", {}).get("radius", 0) + 18) for s in settlements):
                continue
            if road_hash is not None and road_hash.near(x, y, road_keep):
                continue
            candidates.append((i, j, x, y, h, biomes[i][j]))
    rng.shuffle(candidates)

    chosen = []
    min_distance = ws * 0.035
    remaining = candidates
    while remaining and len(chosen) < wanted:
        grid = PointHash(min_distance)
        for c in chosen:
            grid.add(c[2], c[3])
        rest = []
        for item in remaining:
            if len(chosen) >= wanted:
                break
            if grid.near(item[2], item[3], min_distance):
                rest.append(item)
                continue
            chosen.append(item)
            grid.add(item[2], item[3])
        remaining = rest
        min_distance *= 0.8
        if min_distance < ws * 0.008:
            break

    type_order = list(POI_TYPES)
    rng.shuffle(type_order)
    used_counts = {t: 0 for t in POI_TYPES}
    used_names = set()
    for idx, (i, j, x, y, _, biome) in enumerate(chosen, 1):
        rel_h = heights[i][j] - settings.sea_level
        slope = slopes[i][j]
        best_type, best_score = type_order[0], -1e9
        for order, t in enumerate(type_order):
            score = poi_type_suitability(t, biome, rel_h, slope) * 1.5 - used_counts[t] * 0.9 - order * 0.01
            if score > best_score:
                best_type, best_score = t, score
        poi_type = best_type
        used_counts[poi_type] += 1

        base = settlement_name(rng, used_names)
        display_name = f"{base} {POI_LABELS[poi_type]}"
        z = sample_terrain(heights, x, y, half, spacing)
        stable_id = f"ow{settings.seed}_poi_{idx:03d}"
        marker = bpy.data.objects.new(f"POI_{idx:03d}_{poi_type}", None)
        marker.empty_display_type = "SPHERE"
        marker.empty_display_size = 2.6
        marker.location = (x, y, z + 0.5)
        marker["display_name"] = display_name
        marker["poi_type"] = poi_type
        marker["biome"] = biome
        marker["world_seed"] = settings.seed
        marker["world_role"] = "poi_marker"
        marker["grid_i"] = i
        marker["grid_j"] = j
        marker["spawn_scene"] = ""  # Preencher com a cena correspondente no projeto de jogo.
        marker["stable_id"] = stable_id
        stamp_common_metadata(marker, settings, x, y, z, half)
        rd = river_dist[i][j] if river_dist is not None else float("inf")
        marker["distance_to_river"] = float(rd) if rd != float("inf") else -1.0
        nearest = None
        if settlement_records:
            nearest = min(settlement_records, key=lambda r: math.hypot(r["x"] - x, r["y"] - y))
            marker["nearest_settlement_id"] = nearest["id"]
            marker["nearest_settlement"] = nearest["name"]
            marker["distance_to_settlement"] = float(math.hypot(nearest["x"] - x, nearest["y"] - y))
        marker_collection.objects.link(marker)

        scale = rng.uniform(0.75, 1.15)
        base_z = footprint_min_ground(heights, x, y, 3.0 * scale, 3.0 * scale, half, spacing) - 0.2
        add_landmark_model(model_collection, f"OW_Landmark_{idx:03d}_{poi_type}", poi_type,
                           x, y, base_z, scale, rng)
        if records is not None:
            records.append({"id": stable_id, "object": str(marker.name), "name": display_name, "type": poi_type,
                            "x": round(x, 2), "y": round(y, 2), "z": round(z, 2), "biome": biome,
                            "nearest_settlement": nearest["id"] if nearest else ""})
    return len(chosen)


# -----------------------------------------------------------------------------
# Main generation pass


def compute_world_data(settings):
    """Pure-Python world simulation (no bpy writes). Failing here never touches the scene."""
    timings = {}
    t = time.perf_counter()
    rng = random.Random(settings.seed)
    n, half, spacing, heights, moisture, temp_noise = generate_heightfield(settings, rng)
    timings["heightfield"] = time.perf_counter() - t

    t = time.perf_counter()
    relax_heightfield(heights, settings, half, spacing)
    thermal_erosion(heights, settings, half, spacing, iterations=3)
    timings["smoothing"] = time.perf_counter() - t

    t = time.perf_counter()
    rivers = generate_river_network(heights, settings, random.Random(settings.seed ^ 0x52495645), half, spacing)
    if rivers:
        river_labels = carve_rivers(heights, rivers, settings, half, spacing)
    else:
        river_labels = [[-1] * n for _ in range(n)]
    river_dist, river_label = distance_field(river_labels, spacing)
    timings["hydrology"] = time.perf_counter() - t

    t = time.perf_counter()
    sl = settings.sea_level
    coast_dist, _ = distance_field([[0 if h <= sl else -1 for h in row] for row in heights], spacing)
    if rivers:
        reach = settings.world_size * 0.02
        for i in range(n):
            mrow, drow = moisture[i], river_dist[i]
            for j in range(n):
                d = drow[j]
                if d < reach * 3.0:
                    mrow[j] = clamp(mrow[j] + 0.16 * math.exp(-d / reach), 0.0, 1.0)
    biomes, slopes = build_biome_grid(heights, moisture, temp_noise, half, spacing, settings)
    climate = build_climate_grids(heights, slopes, temp_noise, half, spacing, settings)
    timings["biomes"] = time.perf_counter() - t

    t = time.perf_counter()
    settlements = choose_settlements(heights, biomes, slopes, settings, half, spacing,
                                     random.Random(settings.seed ^ 0x5345544C), river_dist, coast_dist)
    roads = plan_roads(settlements, heights, settings, half, spacing, river_dist)
    roads.extend(plan_settlement_layouts(settlements, roads, heights, settings, half, spacing, river_dist))
    # Reject unusable settlements rather than exporting empty city markers.
    retained = {old: new for new, old in enumerate(
        k for k, site in enumerate(settlements) if len(site[7]["layout"]["lots"]) >= 4)}
    settlements = [site for k, site in enumerate(settlements) if k in retained]
    usable_roads = []
    for road in roads:
        if road["a"] not in retained or road["b"] not in retained:
            continue
        road["a"], road["b"] = retained[road["a"]], retained[road["b"]]
        if road.get("internal"):
            road["settlement_index"] = road["a"]
        usable_roads.append(road)
    roads = usable_roads
    road_mask = rasterize_road_mask(roads, n, half, spacing, settings.road_width)
    grade_roads(heights, roads, river_dist, settings, half, spacing)
    flatten_settlement_pads(heights, settlements, settings, half, spacing, river_dist)
    # Terreno mudou: recalcula a inclinação para vegetação, pontos de interesse e cavernas.
    slopes = [[slope_at(heights, i, j, spacing) for j in range(n)] for i in range(n)]
    timings["civilization"] = time.perf_counter() - t

    caves = plan_cave_systems(heights, biomes, slopes, settlements, road_mask, river_dist, settings,
                              half, spacing, random.Random(settings.seed ^ 0x43415645))
    timings["caves"] = 0.0
    result = {
        "n": n, "half": half, "spacing": spacing,
        "heights": heights, "moisture": moisture, "temp_noise": temp_noise,
        "rivers": rivers, "river_dist": river_dist, "river_label": river_label,
        "coast_dist": coast_dist, "biomes": biomes, "slopes": slopes,
        "settlements": settlements, "roads": roads, "road_mask": road_mask, "timings": timings,
        "climate": climate, "caves": caves,
    }
    result["river_export"] = build_river_export(result, settings) if rivers else None
    return result


def build_world_objects(context, settings, data):
    n, half, spacing = data["n"], data["half"], data["spacing"]
    heights, moisture, temp_noise = data["heights"], data["moisture"], data["temp_noise"]
    slopes, biomes = data["slopes"], data["biomes"]
    rivers, roads, settlements = data["rivers"], data["roads"], data["settlements"]
    river_dist, river_label = data["river_dist"], data["river_label"]
    smooth = bool(getattr(settings, "smooth_shading", True))
    climate = data.get("climate")

    root = bpy.data.collections.new(ROOT_COLLECTION)
    context.scene.collection.children.link(root)
    terrain_col = create_child_collection(root, "Terrain")
    water_col = create_child_collection(root, "Water")
    roads_col = create_child_collection(root, "Roads")
    vegetation_col = create_child_collection(root, "Vegetation")
    settlements_col = create_child_collection(root, "Settlements")
    poi_col = create_child_collection(root, "POI_Markers")
    landmarks_col = create_child_collection(root, "Landmarks")
    collision_col = create_child_collection(root, "Collision")
    ensure_all_materials(settings.seed)

    # Continuous terrain mesh with the actual v0.4.6 packed biome/road/river albedo.
    # v0.5 river and road samples are world-space XY polylines.
    verts = []
    for i in range(n):
        x = -half + i * spacing
        row = heights[i]
        for j in range(n):
            y = -half + j * spacing
            verts.append((x, y, row[j]))

    hole_mask = _cave_hole_mask(data.get("caves", []), n, half, spacing)
    faces = []
    for i in range(n - 1):
        for j in range(n - 1):
            if hole_mask[i][j]:
                continue
            v00 = i * n + j
            v10 = v00 + n
            v11 = v10 + 1
            v01 = v00 + 1
            if (i + j) % 2 == 0:
                faces.extend(((v00, v10, v11), (v00, v11, v01)))
            else:
                faces.extend(((v00, v10, v01), (v10, v11, v01)))

    street_width = float(getattr(settings, "street_width", 4.2))
    road_paths_for_texture = [
        (r["points"], street_width if r.get("internal") else float(settings.road_width))
        for r in roads if len(r.get("points", [])) >= 2
    ]
    plaza_centers = [(site[2], site[3]) for site in settlements]
    river_paths_for_texture = [
        [(float(p[0]), float(p[1])) for p in river.get("points", [])]
        for river in rivers if len(river.get("points", [])) >= 2
    ]
    terrain_image = create_terrain_albedo_texture(
        biomes, road_paths_for_texture, river_paths_for_texture, settings, half,
        climate=climate, slopes=slopes, plaza_centers=plaza_centers
    )
    terrain_material = create_terrain_surface_material(terrain_image, settings.seed)
    terrain_obj = make_object(
        "OW_Terrain", verts, faces, terrain_col, [terrain_material.name],
        [0] * len(faces), smooth=smooth
    )
    terrain_obj["world_role"] = "continuous_terrain"
    terrain_obj["world_seed"] = settings.seed
    terrain_obj["world_size"] = settings.world_size
    terrain_obj["terrain_resolution"] = n
    terrain_obj["sea_level"] = settings.sea_level
    terrain_obj["biome_system"] = "packed interpolated albedo texture"
    terrain_obj["schema_version"] = METADATA_SCHEMA_VERSION
    terrain_obj["generator_version"] = GENERATOR_VERSION
    terrain_obj["smooth_shading"] = smooth
    terrain_obj["grid_spacing"] = spacing
    terrain_obj["grid_origin_x"] = -half
    terrain_obj["grid_origin_y"] = -half
    terrain_obj["albedo_texture"] = terrain_image.name
    terrain_obj["road_representation"] = "painted_into_terrain_albedo"
    terrain_obj["river_representation"] = "painted_into_terrain_albedo_over_carved_channel"
    terrain_obj["road_texture_resolution"] = int(settings.road_texture_resolution)
    terrain_obj["godot_import_hint"] = (
        "OW_Terrain uses one packed image albedo for biomes, roads and river tint. "
        "OverworldUV is TEXCOORD_0; keep the material and image embedded in GLB."
    )

    # v0.13: só OverworldUV. A antiga WorldUV era exportada como TEXCOORD_1
    # sem nenhum material usando, pesando no GLB.
    normalized_uv = terrain_obj.data.uv_layers.new(name="OverworldUV")
    for poly in terrain_obj.data.polygons:
        for loop_index in poly.loop_indices:
            vertex_index = terrain_obj.data.loops[loop_index].vertex_index
            px, py, _ = terrain_obj.data.vertices[vertex_index].co
            normalized_uv.data[loop_index].uv = (
                (px + half) / settings.world_size,
                (py + half) / settings.world_size,
            )
    try:
        normalized_uv.active_render = True
        terrain_obj.data.uv_layers.active = normalized_uv
    except Exception:
        pass

    # Oceano plano fora da costa, grande o bastante para esconder a borda do mapa.
    ocean_half = settings.world_size * 0.82
    ocean_verts = [
        (-ocean_half, -ocean_half, settings.sea_level),
        (ocean_half, -ocean_half, settings.sea_level),
        (ocean_half, ocean_half, settings.sea_level),
        (-ocean_half, ocean_half, settings.sea_level),
    ]
    ocean_obj = make_object("OW_Ocean", ocean_verts, [(0, 1, 2, 3)], water_col, ["OW_OceanWater"], [0],
                            smooth=True)
    if ocean_obj:
        ocean_obj["world_role"] = "ocean_surface"

    # OW_Rivers is the data marker (river_data_json stays the authoritative channel contract).
    # The carved channel lives in OW_Terrain; the water itself is OW_RiverWater (below).
    river_obj = None
    if rivers:
        river_obj = bpy.data.objects.new("OW_Rivers", None)
        river_obj.empty_display_type = "PLAIN_AXES"
        river_obj.empty_display_size = 6.0
        water_col.objects.link(river_obj)
    total_river_length = sum(r["length"] for r in rivers)
    if river_obj:
        river_obj["world_role"] = "river_surfaces"
        river_obj["river_count"] = len(rivers)
        river_obj["total_length_m"] = float(total_river_length)
        river_obj["schema_version"] = METADATA_SCHEMA_VERSION
        river_obj["rivers_json"] = json.dumps([
            {"id": r["id"], "length": round(r["length"], 1), "mouth": r["mouth"], "joins": r["joins"],
             "source": [round(r["source"][0], 1), round(r["source"][1], 1)]}
            for r in rivers
        ])
        river_export = data.get("river_export")
        if river_export is not None:
            river_obj["river_data_json"] = json.dumps(river_export, ensure_ascii=False, separators=(",", ":"))
            river_obj["river_data_schema"] = RIVER_DATA_SCHEMA
            river_obj["river_data_schema_version"] = RIVER_DATA_SCHEMA_VERSION
            river_obj["river_data_valid"] = bool(river_export["validation"]["ok"])
        river_obj["river_rendering"] = "carved_with_water_surface"
        river_obj["godot_import_hint"] = ("Water surfaces are exported as OW_RiverWater: flat across each cross-section "
                                          "at water_z, meeting the banks like the sea. river_data_json remains the "
                                          "channel contract (bed_z, water_z, half_widths).")

    # Lâminas de água dos rios, no mesmo padrão do mar: superfície plana em cada seção transversal,
    # na altura water_z, com as margens encontrando o terreno.
    if rivers:
        water_verts, water_faces, water_uvs = build_river_mesh(rivers, heights, half, spacing, settings)
        river_water = make_object("OW_RiverWater", water_verts, water_faces, water_col,
                                  ["OW_RiverWater"], smooth=True)
        if river_water:
            river_water["world_role"] = "river_water_surface"
            river_water["water_material"] = "OW_RiverWater"
            river_water["river_count"] = len(rivers)
        create_river_details(water_col, rivers, heights, half, spacing, settings,
                             random.Random(settings.seed ^ 0x52495645))

    road_hash = PointHash(16.0)
    bridge_count = 0
    for road in roads:
        # Amostragem densa: ruas internas têm poucos vértices e deixariam buracos na proteção.
        for x, y in resample_polyline(road["points"], 2.0):
            road_hash.add(x, y)
        bridge_count += road_z_profile(road["points"], heights, river_dist, settings, half, spacing)[1]
    road_mask = data.get("road_mask")
    if terrain_obj is not None and road_mask is not None:
        attr = terrain_obj.data.color_attributes.new(ROAD_MASK_ATTR, "FLOAT_COLOR", "POINT")
        flat = []
        for row in road_mask:
            for m in row:
                flat.extend((m, m, m, 1.0))
        attr.data.foreach_set("color", flat)
        terrain_obj["road_mask_attribute"] = ROAD_MASK_ATTR
    road_obj = None
    if roads:
        # OW_Roads is a metadata marker: roads are painted into OW_Terrain (no geometry, no collision).
        road_obj = bpy.data.objects.new("OW_Roads", None)
        road_obj.empty_display_type = "PLAIN_AXES"
        road_obj.empty_display_size = 6.0
        roads_col.objects.link(road_obj)
        road_obj["world_role"] = "settlement_roads"
        road_obj["connected_settlement_links"] = sum(not r.get("internal", False) for r in roads)
        road_obj["internal_streets"] = sum(r.get("internal", False) for r in roads)
        road_obj["total_length_m"] = float(sum(r["length"] for r in roads))
        road_obj["bridge_crossings"] = bridge_count
        road_obj["schema_version"] = METADATA_SCHEMA_VERSION
        road_obj["road_rendering"] = "terrain_texture"
        road_obj["road_mask_attribute"] = ROAD_MASK_ATTR
        road_obj["road_polylines_json"] = json.dumps([
            [[round(p[0], 1), round(p[1], 1)] for p in r["points"][::4] + [r["points"][-1]]] for r in roads
        ])
        road_obj["godot_import_hint"] = ("Roads are the OW_RoadMask vertex colour (COLOR_0) on OW_Terrain; "
                                         "polylines here are for navigation/AI only.")

    witch_hut = plan_witch_hut(heights, biomes, slopes, settlements, settings, half, spacing,
                               river_dist, road_hash)
    hut_clear = (witch_hut[0], witch_hut[1], 15.0) if witch_hut else None
    tree_count = create_vegetation(vegetation_col, heights, biomes, slopes, settings, half, spacing,
                                   random.Random(settings.seed ^ 0x54524545), river_dist, road_hash, settlements,
                                   climate=climate, caves=data.get("caves", []), clear_center=hut_clear)
    settlement_records = []
    settlement_count, building_count = create_settlements(
        settlements_col, settlements_col, settlements, heights, settings, half, spacing,
        random.Random(settings.seed ^ 0x424C4447), river_dist, river_label, road_hash,
        random.Random(settings.seed ^ 0x4E414D45), settlement_records,
    )
    if witch_hut:
        create_witch_hut(landmarks_col, witch_hut[0], witch_hut[1], witch_hut[2],
                         random.Random(settings.seed ^ 0x48555454))
    poi_records = []
    poi_count = create_points_of_interest(
        poi_col, landmarks_col, heights, biomes, slopes, settlements, settings, half, spacing,
        random.Random(settings.seed ^ 0x504F4953), river_dist, settlement_records, poi_records,
        road_hash=road_hash,
    )
    if road_obj and settlement_records:
        road_obj["roads_json"] = json.dumps([
            {"from": settlement_records[r["a"]]["id"], "to": settlement_records[r["b"]]["id"],
             "length": round(r["length"], 1), "fallback": r["fallback"]}
            for r in roads if not r.get("internal", False) and r["a"] < len(settlement_records) and r["b"] < len(settlement_records)
        ])

    # Cavernas: uma malha por sistema, na mesma cena, ligada ao terreno pelos buracos.
    caves_col = create_child_collection(root, "Caves")
    for k, cave in enumerate(data.get("caves", [])):
        cv, cf, cm = _cave_mesh_data(cave)
        cave_obj = make_object(f"OW_Cave_{k + 1}", cv, cf, caves_col, ["OW_Stone", "OW_RoadDirt"], cm, smooth=False)
        if cave_obj is None:
            continue
        cave_obj["world_role"] = "cave"
        cave_obj["cave_kind"] = cave["kind"]
        cave_obj["generated_by"] = GENERATOR_NAME
        if settings.generate_collision:
            cc_mesh = cave_obj.data.copy()
            cc_mesh.name = f"OW_Cave_{k + 1}CollisionMesh"
            cc_mesh.materials.clear()
            cc_obj = bpy.data.objects.new(f"OW_Cave_{k + 1}-colonly", cc_mesh)
            cc_obj.display_type = "WIRE"
            cc_obj.hide_render = True
            cc_obj["world_role"] = "cave_collision"
            collision_col.objects.link(cc_obj)
    # Colisão opcional duplicada com a convenção de nome -colonly usada em importadores Godot.
    if settings.generate_collision and terrain_obj is not None:
        col_mesh = terrain_obj.data.copy()
        col_mesh.name = "OW_TerrainCollisionMesh"
        col_mesh.materials.clear()
        col_obj = bpy.data.objects.new("OW_Terrain-colonly", col_mesh)
        col_obj.display_type = "WIRE"
        col_obj.hide_render = True
        col_obj["world_role"] = "terrain_collision"
        col_obj["import_hint"] = "Terrain collider mesh; verify naming convention in your Godot import pipeline."
        col_obj["schema_version"] = METADATA_SCHEMA_VERSION
        collision_col.objects.link(col_obj)

    # Metadados globais para localizar rapidamente as configurações após salvar/exportar.
    world_meta = bpy.data.objects.new("OW_WorldMetadata", None)
    world_meta.empty_display_type = "PLAIN_AXES"
    world_meta.empty_display_size = 12.0
    world_meta.location = (0.0, 0.0, 0.0)
    world_meta["generator"] = GENERATOR_NAME
    world_meta["generator_version"] = GENERATOR_VERSION
    world_meta["schema_version"] = METADATA_SCHEMA_VERSION
    world_meta["terrain_albedo_texture"] = terrain_image.name
    world_meta["texture_export_mode"] = "packed_images_in_glb"
    world_meta["building_texture_mode"] = "packed_tileable_images_with_surface_projected_uvs"
    world_meta["world_seed"] = settings.seed
    world_meta["world_size"] = settings.world_size
    world_meta["terrain_resolution"] = n
    world_meta["sea_level"] = settings.sea_level
    world_meta["grid_spacing"] = spacing
    world_meta["river_count"] = len(rivers)
    world_meta["river_total_length_m"] = float(total_river_length)
    world_meta["river_data_object"] = "OW_Rivers" if rivers else ""
    world_meta["river_data_schema"] = RIVER_DATA_SCHEMA
    world_meta["river_data_schema_version"] = RIVER_DATA_SCHEMA_VERSION
    world_meta["settlement_count"] = settlement_count
    world_meta["settlement_buildings"] = building_count
    world_meta["poi_count"] = poi_count
    world_meta["witch_hut_xy"] = [round(witch_hut[0], 1), round(witch_hut[1], 1)] if witch_hut else None
    world_meta["tree_count"] = tree_count
    world_meta["road_links"] = len(roads)
    world_meta["collision_object"] = "OW_Terrain-colonly" if settings.generate_collision else ""
    world_meta["settlements_json"] = json.dumps(settlement_records)
    world_meta["pois_json"] = json.dumps(poi_records)
    world_meta["godot_import_hint"] = ("World summary. Objects ending in '-colonly' are collision-only; "
                                       "Settlement_* and POI_* empties carry stable_id/world_x/y/z.")
    root.objects.link(world_meta)

    return {
        "resolution": n,
        "rivers": len(rivers),
        "river_length": total_river_length,
        "settlements": settlement_count,
        "buildings": building_count,
        "pois": poi_count,
        "trees": tree_count,
        "roads": len(roads),
        "bridges": bridge_count,
        "triangles": len(faces),
    }


def _stash_previous(collection):
    """Renames the previous world out of the way so the new one gets exact names."""
    if collection is None:
        return None
    renamed = []
    seen_objects = set()
    for col in list(iter_collection_tree(collection)):
        for obj in list(col.objects):
            if obj.name in seen_objects:
                continue
            seen_objects.add(obj.name)
            original = obj.name
            obj.name = original + PREVIOUS_SUFFIX
            renamed.append((obj, original))
        original = col.name
        col.name = original + PREVIOUS_SUFFIX
        renamed.append((col, original))
    return {"root": collection, "renamed": renamed}


def _restore_previous(backup):
    if not backup:
        return
    for idblock, original in reversed(backup["renamed"]):
        try:
            idblock.name = original
        except ReferenceError:
            pass


def _purge_orphan_generated_data():
    """Remove imagens/materiais OW_* sem usuários, acumulados entre gerações."""
    removed = 0
    for image in list(bpy.data.images):
        if image.name.startswith("OW_") and image.users == 0:
            image.use_fake_user = False
            bpy.data.images.remove(image)
            removed += 1
    for material in list(bpy.data.materials):
        if material.name.startswith("OW_") and material.users == 0:
            bpy.data.materials.remove(material)
            removed += 1
    return removed


def generate_overworld(context, settings):
    start = time.perf_counter()
    # 1) Simulação completa em memória; se falhar, a cena fica intacta.
    data = compute_world_data(settings)
    # 2) Construção: o mundo anterior é renomeado e só é apagado após sucesso.
    previous = bpy.data.collections.get(ROOT_COLLECTION)
    backup = _stash_previous(previous)
    try:
        t = time.perf_counter()
        stats = build_world_objects(context, settings, data)
        data["timings"]["blender_objects"] = time.perf_counter() - t
    except Exception:
        new_root = bpy.data.collections.get(ROOT_COLLECTION)
        if new_root is not None and new_root is not previous:
            remove_collection_tree(new_root)
        _restore_previous(backup)
        raise
    if previous is not None:
        remove_collection_tree(previous)
    _purge_orphan_generated_data()
    stats["river_sidecar"] = ""
    stats["river_data_valid"] = None
    export = data.get("river_export")
    if export is not None:
        stats["river_data_valid"] = bool(export["validation"]["ok"])
        path = river_sidecar_path()
        if path and getattr(settings, "export_river_sidecar", True):
            try:
                text = json.dumps(export, ensure_ascii=False, separators=(",", ":"))
                write_river_sidecar(path, text)
                stats["river_sidecar"] = path
                obj = bpy.data.objects.get("OW_Rivers")
                if obj is not None:
                    obj["river_data_sidecar"] = path
            except OSError as exc:
                print(f"[Overworld] river sidecar not written: {exc}")
    stats["seconds"] = time.perf_counter() - start
    stats["timings"] = data["timings"]
    return stats


# -----------------------------------------------------------------------------
# Blender UI


# -----------------------------------------------------------------------------
# River channel data export (authoritative, from the same samples used to carve OW_Terrain)

RIVER_DATA_SCHEMA = "daggerfall.overworld.rivers"
RIVER_DATA_SCHEMA_VERSION = 1


def _inverse_smoothstep(value):
    value = clamp(value, 0.0, 1.0)
    return 0.5 - math.sin(math.asin(1.0 - 2.0 * value) / 3.0)


def build_river_export(data, settings):
    """Builds the versioned river JSON contract from the carving samples (never from textures)."""
    n, half, spacing = data["n"], data["half"], data["spacing"]
    heights = data["heights"]
    rivers_out = []
    for river in data["rivers"]:
        pts = river["points"]
        samples = []
        arc = 0.0
        count = len(pts)
        for k, (x, y, w, d) in enumerate(pts):
            if k > 0:
                arc += math.hypot(x - pts[k - 1][0], y - pts[k - 1][1])
            a = pts[max(0, k - 1)]
            b = pts[min(count - 1, k + 1)]
            tx, ty = b[0] - a[0], b[1] - a[1]
            tl = math.hypot(tx, ty) or 1.0
            tx, ty = tx / tl, ty / tl
            lx, ly = -ty, tx  # left normal when looking downstream (Z-up, counter-clockwise)
            wet = river["wet_half_widths"][k]
            samples.append({
                "i": k,
                "s": round(arc, 3),
                "p": [round(x, 3), round(y, 3)],
                "t": [round(tx, 5), round(ty, 5)],
                "left": [round(x + lx * wet, 3), round(y + ly * wet, 3)],
                "right": [round(x - lx * wet, 3), round(y - ly * wet, 3)],
                "bed_z": round(river["bed_z"][k], 3),
                "water_z": round(river["water_z"][k], 3),
                "ground_z_pre": round(river["ground_z"][k], 3),
                "terrain_z": round(sample_terrain(heights, x, y, half, spacing), 3),
                "depth": round(d, 3),
                "bed_half_width": round(river["bed_half_widths"][k], 3),
                "outer_half_width": round(river["outer_half_widths"][k], 3),
                "wet_half_width": round(wet, 3),
                "wet_width": round(wet * 2.0, 3),
                "overbank": bool(river["overbank"][k]),
            })
        cells = [list(divmod(c, n)) for c in river["cells"]]
        rivers_out.append({
            "id": river["id"],
            "stable_id": f"ow{settings.seed}_river_{river['id']:02d}",
            "mouth": river["mouth"],
            "joins": river["joins"],
            "joins_stable_id": (f"ow{settings.seed}_river_{river['joins']:02d}" if river["joins"] >= 0 else ""),
            "length": round(river["length"], 3),
            "sample_count": len(samples),
            "drainage_cells": cells,
            "samples": samples,
        })
    export = {
        "schema": RIVER_DATA_SCHEMA,
        "schema_version": RIVER_DATA_SCHEMA_VERSION,
        "generator": GENERATOR_NAME,
        "generator_version": GENERATOR_VERSION,
        "world_seed": settings.seed,
        "coordinate_system": {
            "space": "Blender world space of OW_Terrain (object transform is identity)",
            "handedness": "right-handed",
            "up_axis": "+Z",
            "units": "meters (1 Blender unit)",
            "horizontal_axes": "x = east, y = north",
            "godot_gltf_conversion": "Godot position = Vector3(x, z, -y) when using the default glTF +Y-up export",
        },
        "terrain_grid": {
            "object": "OW_Terrain",
            "resolution": n,
            "origin": [-half, -half],
            "spacing": spacing,
            "world_size": settings.world_size,
            "vertex_formula": "x = origin[0] + grid_i * spacing, y = origin[1] + grid_j * spacing",
            "triangulation": "cell (i,j): diagonal v00-v11 when (i+j) even, v10-v01 when odd",
            "sea_level": settings.sea_level,
        },
        "direction": "samples and drainage_cells are ordered upstream (source) -> downstream (mouth/junction)",
        "sample_spacing": spacing * 0.5,
        "sample_spacing_meaning": "target arc-length distance between consecutive samples; last segment may be shorter",
        "width_meaning": {
            "bed_half_width": "HALF width of the flat carved bed (terrain == bed_z inside it)",
            "outer_half_width": "HALF width where carving fades to zero (terrain untouched beyond)",
            "wet_half_width": "HALF width where the carved bank rises to water_z; left/right bank points use it",
            "wet_width": "FULL water-surface width = 2 * wet_half_width",
        },
        "cross_section_profile": {
            "formula": ("z(dist) = ground - (ground - bed_z) * w; w = 1 if dist <= bed_half_width else "
                        "1 - smoothstep((dist - bed_half_width) / (outer_half_width - bed_half_width)); "
                        "smoothstep(t) = 3t^2 - 2t^3; dist is perpendicular distance to the centerline"),
            "ground": "pre-carve terrain height; ground_z_pre is the value at the centerline",
            "combination": "per terrain vertex the minimum over all samples/rivers is applied",
        },
        "water_surface_policy": ("Flat across each cross-section at water_z; water_z is non-increasing downstream; "
                                 "water_z = min(previous water_z, bed_z + 0.62 * depth). Build the surface from "
                                 "left/right bank points at water_z and clip against the terrain."),
        "sample_format": {
            "i": "sample index", "s": "arc length from source (m)", "p": "centerline [x, y]",
            "t": "unit tangent [x, y] pointing downstream", "left": "left bank [x, y] (left of tangent)",
            "right": "right bank [x, y]", "bed_z": "carved bed elevation", "water_z": "water surface elevation",
            "ground_z_pre": "terrain at centerline before carving", "terrain_z": "final OW_Terrain height at p",
            "depth": "nominal channel depth", "overbank": "true when water_z exceeds pre-carve ground (lake/spill)",
        },
        "drainage_cells_format": "[grid_i, grid_j] of the original D8 drainage route used to build the centerline",
        "source": "carving samples from the generator; no texture/albedo/mask color detection is involved",
        "rivers": rivers_out,
    }
    export["validation"] = validate_river_export(export, data)
    return export


def validate_river_export(export, data):
    """Sanity checks embedded in the export so consumers can trust it."""
    spacing, half, n = data["spacing"], data["half"], data["n"]
    report = {"ok": True, "rivers": []}
    for river in export["rivers"]:
        samples = river["samples"]
        cells = river["drainage_cells"]
        cell_set = {(c[0], c[1]) for c in cells}
        problems = []
        if len(samples) < 2:
            problems.append("fewer than 2 samples")
        off_route = inside_fail = width_fail = order_fail = 0
        prev_water = float("inf")
        prev_s = -1.0
        for smp in samples:
            x, y = smp["p"]
            gi, gj = (x + half) / spacing, (y + half) / spacing
            near = min((math.hypot(gi - ci, gj - cj) for ci, cj in cell_set
                        if abs(ci - gi) <= 3 and abs(cj - gj) <= 3), default=99.0)
            if near > 1.5:
                off_route += 1
            if smp["terrain_z"] > smp["water_z"] + 0.05:
                inside_fail += 1
            if not (0.0 < smp["bed_half_width"] <= smp["wet_half_width"] + 1e-6 <= smp["outer_half_width"] + 2e-3):
                width_fail += 1
            if smp["water_z"] > prev_water + 1e-3 or smp["s"] < prev_s:
                order_fail += 1
            prev_water, prev_s = smp["water_z"], smp["s"]
        result = {
            "id": river["id"], "samples": len(samples),
            "samples_off_drainage_route": off_route,
            "samples_center_above_water": inside_fail,
            "samples_bad_width": width_fail,
            "samples_bad_order": order_fail,
        }
        if off_route or width_fail or order_fail or len(samples) < 2:
            report["ok"] = False
        # Center above water can legitimately happen where another river or road grading overlaps; warn only.
        if inside_fail > max(2, len(samples) * 0.05):
            result["warning"] = "centerline terrain above water_z on more than 5% of samples"
        report["rivers"].append(result)
    return report


def river_sidecar_path(obj=None):
    if not bpy.data.filepath:
        return ""
    base = bpy.path.basename(bpy.data.filepath)
    stem = base[:-6] if base.lower().endswith(".blend") else base
    return bpy.path.abspath("//" + stem + "_rivers.json")


def write_river_sidecar(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def _validate_glb(path):
    """Confere o GLB recém-exportado: estrutura, extras, primitivas e tamanho.

    Retorna (resumo, avisos). É Python puro de propósito, para poder ser
    testado fora do Blender.
    """
    warnings = []
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        return "", [f"não foi possível reler o GLB exportado: {exc}"]
    if len(data) < 20 or data[:4] != b"glTF":
        return "", ["arquivo exportado não é um GLB válido (cabeçalho glTF ausente)"]
    try:
        chunk_len = struct.unpack("<I", data[12:16])[0]
        gltf = json.loads(data[20:20 + chunk_len])
    except Exception as exc:
        return "", [f"JSON do GLB ilegível: {exc}"]
    nodes = gltf.get("nodes", [])
    names = [n.get("name", "") for n in nodes]
    primitives = sum(len(m.get("primitives", [])) for m in gltf.get("meshes", []))
    extras = sum(1 for n in nodes if n.get("extras"))
    images = gltf.get("images", [])
    jpeg = sum(1 for im in images if im.get("mimeType") == "image/jpeg")
    if "OW_Terrain" not in names:
        warnings.append("OW_Terrain não está no GLB")
    if extras == 0:
        warnings.append("nenhum nó com extras/metadados — o jogo só terá os nomes dos nós")
    if any(name.endswith("-colonly") for name in names):
        warnings.append("malha -colonly incluída na exportação")
    summary = (f"{len(data) / 1000000.0:.1f} MB, {len(nodes)} nós, "
               f"{primitives} primitivas, {extras} nós com metadados, "
               f"{len(images)} imagens ({jpeg} JPEG)")
    return summary, warnings


class OVERWORLD_OT_export_godot_glb(bpy.types.Operator, ExportHelper):
    """Export the generated overworld as one GLB with the terrain image embedded."""
    bl_idname = "overworld.export_godot_glb"
    bl_label = "Exportar para Godot (.glb)"
    bl_description = ("Exporta a coleção Overworld_Generated em um único GLB. As texturas do terreno e "
                      "das construções são incorporadas ao arquivo, sem PNGs externos separados")
    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb", options={"HIDDEN"})

    def execute(self, context):
        root = bpy.data.collections.get(ROOT_COLLECTION)
        terrain = bpy.data.objects.get("OW_Terrain")
        if root is None or terrain is None or terrain.type != "MESH":
            self.report({"ERROR"}, "Gere o overworld antes de exportar.")
            return {"CANCELLED"}
        if not any(layer.name == "OverworldUV" for layer in terrain.data.uv_layers):
            self.report({"ERROR"}, "OW_Terrain não tem a UV OverworldUV necessária à textura.")
            return {"CANCELLED"}

        # Collect and pack every image texture referenced by generated mesh materials.
        # GLB embeds these images in the binary container, so terrain and architecture
        # textures travel with their meshes instead of becoming external sidecar files.
        export_images = []
        for obj in root.all_objects:
            if obj.type != "MESH" or not obj.data:
                continue
            for slot in obj.data.materials:
                if not slot or not slot.use_nodes or not slot.node_tree:
                    continue
                for node in slot.node_tree.nodes:
                    if node.type == "TEX_IMAGE" and node.image is not None and node.image not in export_images:
                        export_images.append(node.image)
        if not any(image.name.startswith("OW_TerrainAlbedo_") for image in export_images):
            self.report({"ERROR"}, "O material de OW_Terrain não tem a textura de biomas ligada. Regenere o overworld.")
            return {"CANCELLED"}
        try:
            for image in export_images:
                if image.packed_file is None:
                    image.pack()
        except Exception as exc:
            self.report({"ERROR"}, f"Não foi possível empacotar a textura: {exc}")
            return {"CANCELLED"}

        previous_selected = list(context.selected_objects)
        previous_active = context.view_layer.objects.active
        result = None
        try:
            # Export only the generated world hierarchy, not the user's cameras/lights
            # or unrelated scene objects.
            for obj in list(context.selected_objects):
                obj.select_set(False)
            include_collision = bool(getattr(
                getattr(context.scene, "overworld_gen", None),
                "export_collision_mesh", False))
            exportable = []
            for obj in root.all_objects:
                if obj.name.endswith("-colonly") and not include_collision:
                    continue
                view_obj = context.view_layer.objects.get(obj.name)
                if view_obj is not None and not obj.hide_get():
                    obj.select_set(True)
                    exportable.append(obj)
            if terrain not in exportable:
                self.report({"ERROR"}, "OW_Terrain não está disponível na View Layer ativa.")
                return {"CANCELLED"}
            context.view_layer.objects.active = terrain
            if not hasattr(bpy.ops, "export_scene") or not hasattr(bpy.ops.export_scene, "gltf"):
                self.report({"ERROR"}, "Exportador glTF não disponível. Ative a extensão glTF 2.0 do Blender.")
                return {"CANCELLED"}
            # v0.13: sem vertex colors (a máscara de estradas já está pintada na
            # textura; COLOR_0/COLOR_1 só pesavam) e imagens em JPEG quando o
            # exportador oferece a opção — nenhuma textura do mundo tem alfa.
            color_options = {}
            export_properties = bpy.ops.export_scene.gltf.get_rna_type().properties
            if "export_colors" in export_properties:
                color_options["export_colors"] = False
            elif "export_vertex_color" in export_properties:
                color_options["export_vertex_color"] = "NONE"
            if "export_image_format" in export_properties:
                formats = {item.identifier for item in
                           export_properties["export_image_format"].enum_items}
                if "JPEG" in formats:
                    color_options["export_image_format"] = "JPEG"
            if "export_jpeg_quality" in export_properties:
                color_options["export_jpeg_quality"] = 88
            result = bpy.ops.export_scene.gltf(
                filepath=self.filepath,
                export_format="GLB",
                use_selection=True,
                export_materials="EXPORT",
                export_texcoords=True,
                export_normals=True,
                **color_options,
                export_extras=True,
                export_yup=True,
                export_cameras=False,
                export_lights=False,
                export_animations=False,
            )
        except Exception as exc:
            self.report({"ERROR"}, f"Falha ao exportar GLB: {exc}")
            return {"CANCELLED"}
        finally:
            for obj in list(context.selected_objects):
                obj.select_set(False)
            for obj in previous_selected:
                live_obj = context.view_layer.objects.get(obj.name)
                if live_obj is not None:
                    live_obj.select_set(True)
            if previous_active is not None:
                context.view_layer.objects.active = context.view_layer.objects.get(previous_active.name)
            else:
                context.view_layer.objects.active = None

        if not result or "FINISHED" not in result:
            self.report({"ERROR"}, "O exportador glTF não concluiu a exportação.")
            return {"CANCELLED"}
        summary, warnings = _validate_glb(self.filepath)
        for warning in warnings:
            self.report({"WARNING"}, f"GLB exportado, mas: {warning}.")
        self.report({"INFO"}, f"GLB exportado ({summary}). Importe este único arquivo no Godot.")
        print(f"[Overworld] GLB validado: {summary}; avisos: {warnings or 'nenhum'}")
        return {"FINISHED"}


class OVERWORLD_OT_export_river_data(bpy.types.Operator, ExportHelper):
    bl_idname = "overworld.export_river_data"
    bl_label = "Exportar dados dos rios (JSON)"
    bl_description = ("Grava o JSON autoritativo dos canais de rio (o mesmo guardado em OW_Rivers) "
                      "para reconstruir a superfície de água no Godot")
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        default = river_sidecar_path()
        self.filepath = default or "OW_Rivers_rivers.json"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        obj = bpy.data.objects.get("OW_Rivers")
        if obj is None or not obj.get("river_data_json"):
            self.report({"WARNING"}, "Sem dados de rios: gere o overworld com rios primeiro.")
            return {"CANCELLED"}
        try:
            write_river_sidecar(self.filepath, obj["river_data_json"])
        except OSError as exc:
            self.report({"ERROR"}, f"Não foi possível gravar: {exc}")
            return {"CANCELLED"}
        obj["river_data_sidecar"] = self.filepath
        self.report({"INFO"}, f"Dados dos rios exportados: {self.filepath}")
        return {"FINISHED"}


class OverworldGenSettings(bpy.types.PropertyGroup):
    seed: IntProperty(name="Seed", default=17, min=0, max=2147483647)
    world_size: FloatProperty(name="Largura do mundo", description="Tamanho total do terreno em unidades Blender (normalmente metros)", default=4096.0, min=512.0, max=20000.0, unit="LENGTH")
    terrain_resolution: IntProperty(name="Resolução (vértices por lado)", default=193, min=65, max=513)
    sea_level: FloatProperty(name="Nível do mar", default=0.0, min=-30.0, max=30.0, unit="LENGTH")
    terrain_height: FloatProperty(name="Amplitude do relevo", default=28.0, min=5.0, max=100.0, unit="LENGTH")
    mountain_height: FloatProperty(name="Altura das montanhas", default=88.0, min=0.0, max=250.0, unit="LENGTH")

    generate_rivers: BoolProperty(name="Gerar rios", default=True)
    river_count: IntProperty(name="Quantidade de rios", default=5, min=0, max=20)
    river_width: FloatProperty(name="Largura dos rios", default=14.0, min=4.0, max=50.0, unit="LENGTH")
    river_depth: FloatProperty(name="Profundidade dos canais", default=6.0, min=1.0, max=20.0, unit="LENGTH")

    generate_roads: BoolProperty(name="Ligar assentamentos por estradas", default=True)
    road_width: FloatProperty(name="Largura das estradas", default=7.0, min=2.0, max=24.0, unit="LENGTH")
    street_width: FloatProperty(name="Largura das ruas internas", description="Ruas dentro dos assentamentos, mais estreitas que as estradas entre cidades", default=4.2, min=2.0, max=12.0, unit="LENGTH")
    export_collision_mesh: BoolProperty(name="Exportar malha de colisão (-colonly)", description="Inclui OW_Terrain-colonly no GLB; desligado, o GLB fica menor e o Godot pode gerar a colisão do próprio terreno", default=False)
    road_texture_resolution: IntProperty(name="Resolução da textura", description="Resolução da textura de biomas, rios e estradas embutida no terreno", default=2048, min=512, max=4096, step=256)
    settlement_count: IntProperty(name="Quantidade de assentamentos", default=8, min=0, max=50)
    poi_count: IntProperty(name="Quantidade de pontos de interesse", default=24, min=0, max=250)
    vegetation_density: FloatProperty(name="Densidade de árvores", default=0.8, min=0.0, max=1.0)
    export_river_sidecar: BoolProperty(name="Gravar JSON dos rios ao lado do .blend", default=True, description="Grava <arquivo>_rivers.json na pasta do .blend após gerar (se o arquivo já foi salvo)")
    generate_collision: BoolProperty(name="Gerar malha de colisão separada", default=True, description="Cria OW_Terrain-colonly como uma cópia sem materiais; confirme a convenção de importação no projeto Godot")

    # --- v0.2 (aditivos) ---
    coast_irregularity: FloatProperty(name="Irregularidade da costa", description="0 = massa continental arredondada; 1 = baías, penínsulas e vários núcleos de terra", default=0.55, min=0.0, max=1.0)
    domain_warp: FloatProperty(name="Distorção do relevo", description="Domain warping: curva cordilheiras, vales e litoral", default=0.5, min=0.0, max=1.5)
    smoothing_iterations: IntProperty(name="Passes de suavização", description="Relaxamento do heightfield; 0 desliga", default=2, min=0, max=8)
    smoothing_strength: FloatProperty(name="Força da suavização", default=0.5, min=0.0, max=1.0)
    peak_preservation: FloatProperty(name="Preservar picos", description="Quanto a suavização evita rebaixar cristas e picos", default=0.7, min=0.0, max=1.0)
    smooth_shading: BoolProperty(name="Normais suaves no terreno", default=True, description="Sombreamento suave (normais interpoladas) em OW_Terrain")
    settlement_water_affinity: FloatProperty(name="Atração por água", description="Peso de rios e costa na escolha de locais de assentamento", default=0.7, min=0.0, max=2.0)
    climate_coldness: FloatProperty(name="Frio do mundo", description="0 = mundo quente; 1 = mundo gelado. Controla neve no solo, copas nevadas e a proporção de pinheiros", default=0.4, min=0.0, max=1.0)
    cave_count: IntProperty(name="Quantidade de cavernas", description="Entradas subterrâneas: buracos no chão ou gargantas em morros", default=2, min=0, max=8)
    cave_length: FloatProperty(name="Extensão das cavernas", default=90.0, min=40.0, max=200.0, unit="LENGTH")
    show_advanced: BoolProperty(name="Mostrar opções avançadas", default=False)
    road_grading: FloatProperty(name="Terraplanagem das estradas", description="Nivela a faixa da estrada (corte e aterro) e limita a inclinação; 0 desliga", default=1.0, min=0.0, max=1.0)


class OVERWORLD_OT_randomize_seed(bpy.types.Operator):
    bl_idname = "overworld.randomize_seed"
    bl_label = "Seed aleatória"
    bl_description = "Sorteia uma nova seed (a geração é determinística para cada seed)"

    def execute(self, context):
        context.scene.overworld_gen.seed = random.randint(0, 99999999)
        return {"FINISHED"}


class OVERWORLD_OT_generate(bpy.types.Operator):
    bl_idname = "overworld.generate"
    bl_label = "Gerar overworld"
    bl_description = ("Gera um mundo contínuo e determinístico para a seed atual. O mundo anterior em "
                      "Overworld_Generated só é substituído se a nova geração terminar com sucesso")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            result = generate_overworld(context, context.scene.overworld_gen)
        except Exception as exc:
            self.report({"ERROR"}, f"Falha ao gerar o overworld (mundo anterior preservado): {exc}")
            raise
        self.report({"INFO"}, (
            f"Overworld v{GENERATOR_VERSION} gerado em {result['seconds']:.1f}s: resolução {result['resolution']} "
            f"({result['triangles']} triângulos), {result['rivers']} rios ({result['river_length'] / 1000.0:.1f} km), "
            f"{result['settlements']} assentamentos, {result['buildings']} edifícios, {result['roads']} estradas "
            f"({result['bridges']} travessias), {result['pois']} POIs e {result['trees']} árvores."
            + (f" Rios: dados {'válidos' if result['river_data_valid'] else 'com avisos'}"
               + (f", JSON em {result['river_sidecar']}" if result['river_sidecar'] else
                  " (salve o .blend para gravar o JSON ao lado)") + "."
               if result.get('river_data_valid') is not None else "")
        ))
        timings = ", ".join(f"{k} {v:.2f}s" for k, v in result["timings"].items())
        print(f"[Overworld] {timings}")
        return {"FINISHED"}


class OVERWORLD_PT_panel(bpy.types.Panel):
    bl_label = "RPG Overworld Generator"
    bl_idname = "OVERWORLD_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Overworld"

    def draw(self, context):
        s = context.scene.overworld_gen
        layout = self.layout
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(s, "seed")
        row.operator("overworld.randomize_seed", text="", icon="FILE_REFRESH")

        col.separator()
        col.label(text="Geografia")
        col.prop(s, "world_size")
        col.prop(s, "terrain_resolution")
        col.prop(s, "sea_level")
        col.prop(s, "terrain_height")
        col.prop(s, "mountain_height")
        col.prop(s, "coast_irregularity")
        col.prop(s, "climate_coldness")
        col.prop(s, "cave_count")
        if s.cave_count > 0:
            col.prop(s, "cave_length")

        col.separator()
        col.label(text="Hidrografia")
        col.prop(s, "generate_rivers")
        if s.generate_rivers:
            col.prop(s, "river_count")
            col.prop(s, "river_width")
            col.prop(s, "river_depth")
            col.prop(s, "export_river_sidecar")
            col.operator("overworld.export_river_data", icon="EXPORT")

        col.separator()
        col.label(text="Civilização")
        col.prop(s, "settlement_count")
        col.prop(s, "generate_roads")
        if s.generate_roads:
            col.prop(s, "road_width")
            col.prop(s, "street_width")
        col.prop(s, "poi_count")

        col.separator()
        col.label(text="Vegetação e exportação")
        col.prop(s, "vegetation_density")
        col.prop(s, "generate_collision")
        col.prop(s, "export_collision_mesh")
        col.prop(s, "road_texture_resolution")

        col.separator()
        col.prop(s, "show_advanced", icon="PREFERENCES")
        if s.show_advanced:
            box = col.box()
            box.prop(s, "domain_warp")
            box.prop(s, "smoothing_iterations")
            box.prop(s, "smoothing_strength")
            box.prop(s, "peak_preservation")
            box.prop(s, "smooth_shading")
            box.prop(s, "road_grading")
            box.prop(s, "settlement_water_affinity")

        col.separator()
        col.operator("overworld.generate", icon="WORLD", text="Gerar overworld")
        col.operator("overworld.export_godot_glb", icon="EXPORT", text="Exportar para Godot (.glb)")
        col.label(text="GLB incorpora as texturas do terreno e das construções.", icon="INFO")
        col.label(text="A geração substitui Overworld_Generated.", icon="INFO")


classes = (
    OverworldGenSettings,
    OVERWORLD_OT_randomize_seed,
    OVERWORLD_OT_generate,
    OVERWORLD_PT_panel,
    OVERWORLD_OT_export_godot_glb,
    OVERWORLD_OT_export_river_data,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.overworld_gen = PointerProperty(type=OverworldGenSettings)


def unregister():
    if hasattr(bpy.types.Scene, "overworld_gen"):
        del bpy.types.Scene.overworld_gen
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
