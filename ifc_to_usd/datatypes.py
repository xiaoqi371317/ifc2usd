"""
IFC to USD Converter v7.2 - Data Structures
============================================
"""

from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, field


@dataclass
class ConversionStats:
    total_elements: int = 0
    converted_elements: int = 0
    skipped_elements: int = 0
    failed_elements: int = 0
    materials_created: int = 0
    physics_materials_created: int = 0
    static_colliders: int = 0
    attached_colliders: int = 0
    dynamic_bodies: int = 0
    kinematic_bodies: int = 0
    no_physics: int = 0
    iterator_converted: int = 0
    fallback_converted: int = 0
    decomposed_converted: int = 0
    invalid_paths_fixed: int = 0
    spatial_filtered: int = 0
    collision_groups_created: int = 0
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    element_types: Dict[str, int] = field(default_factory=dict)
    filtered_types: Dict[str, int] = field(default_factory=dict)
    physics_classification: Dict[str, int] = field(default_factory=dict)
    conversion_time: float = 0.0

    # ── v7.1 FIX-2: 双维度统计 ──────────────────────────────────
    type_physics_map: Dict[str, Dict[str, int]] = field(
        default_factory=dict)

    # ── v7.1 FIX-3: 跳过原因记录 ────────────────────────────────
    skip_reasons: List[str] = field(default_factory=list)

    # ── v7.1 FIX-1: 材质来源统计 ────────────────────────────────
    material_source_stats: Dict[str, int] = field(
        default_factory=lambda: {
            'geometry': 0,
            'geometry_multi': 0,
            'ifc_style': 0,
            'material_definition': 0,
            'ifc_association': 0,
            'ifc_layer': 0,
            'type_inherited': 0,
            'element_type_infer': 0,
            'fallback_default': 0,
        })


@dataclass
class MaterialInfo:
    name: str = "default"
    diffuse_color: Tuple[float, float, float] = (0.7, 0.7, 0.7)
    specular_color: Optional[Tuple[float, float, float]] = None
    transparency: float = 0.0
    opacity: float = 1.0
    metallic: float = 0.0
    roughness: float = 0.5
    source: str = "fallback_default"
    ifc_id: Optional[int] = None
    style_id: Optional[int] = None
    material_type: str = "default"
    texture_paths: List[str] = field(default_factory=list)
