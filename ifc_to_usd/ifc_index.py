"""
IFC indexing helpers for high-fidelity IFC -> USD conversion.

The converter and web UI both use this module so IFC discovery, material
resolution, metadata extraction, and category grouping stay consistent.
"""

from __future__ import annotations

import json
import math
import re
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .datatypes import MaterialInfo

try:
    import ifcopenshell.util.element as element_util
except Exception:  # pragma: no cover - handled by caller when ifcopenshell is absent
    element_util = None


NEUTRAL_COLOR = (0.7, 0.7, 0.7)

CATEGORY_BASES = OrderedDict([
    ("IfcBuildingElement", {"name": "建筑构件", "icon": "🏗️"}),
    ("IfcDistributionElement", {"name": "机电系统", "icon": "⚙️"}),
    ("IfcDistributionPort", {"name": "连接端口", "icon": "🔌"}),
    ("IfcFurnishingElement", {"name": "家具设备", "icon": "🪑"}),
    ("IfcTransportElement", {"name": "运输设备", "icon": "🚪"}),
    ("IfcReinforcingElement", {"name": "钢筋预应力", "icon": "🔩"}),
    ("IfcFeatureElement", {"name": "特征元素", "icon": "◇"}),
    ("IfcElementAssembly", {"name": "装配构件", "icon": "▦"}),
    ("IfcGeographicElement", {"name": "地理元素", "icon": "⌖"}),
    ("IfcCivilElement", {"name": "土木构件", "icon": "〓"}),
    ("IfcElement", {"name": "其他元素", "icon": "□"}),
])

EXCLUDED_BASES = (
    "IfcOpeningElement",
    "IfcVirtualElement",
    "IfcAnnotation",
    "IfcGrid",
)

SPATIAL_BASES = (
    "IfcSpatialElement",
    "IfcSpatialStructureElement",
    "IfcExternalSpatialElement",
)


def _safe_id(entity: Any) -> int:
    try:
        value = getattr(entity, "id", None)
        if value is None:
            return 0
        return int(value() if callable(value) else value)
    except Exception:
        return 0


def _safe_is_a(entity: Any, type_name: Optional[str] = None) -> Any:
    try:
        fn = getattr(entity, "is_a", None)
        if callable(fn):
            return fn(type_name) if type_name else fn()
        if type_name:
            return str(fn) == type_name
        return str(fn or "")
    except Exception:
        return False if type_name else ""


def _safe_attr(entity: Any, name: str, default: Any = None) -> Any:
    try:
        value = getattr(entity, name, default)
        return default if value is None else value
    except Exception:
        return default


def _finite_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if callable(value):
            value = value()
        value = float(value)
        return value if math.isfinite(value) else default
    except Exception:
        return default


def _clamp01(value: Any, default: float = 0.0) -> float:
    value = _finite_float(value, default)
    if value is None:
        value = default
    return max(0.0, min(1.0, float(value)))


def _color_from_any(value: Any) -> Optional[Tuple[float, float, float]]:
    if value is None:
        return None
    for attrs in (("Red", "Green", "Blue"), ("red", "green", "blue"), ("r", "g", "b")):
        if all(hasattr(value, attr) for attr in attrs):
            parts = []
            for attr in attrs:
                part = _finite_float(getattr(value, attr), None)
                if part is None:
                    return None
                parts.append(max(0.0, min(1.0, part)))
            return tuple(parts)  # type: ignore[return-value]
    if isinstance(value, (tuple, list)) and len(value) >= 3:
        parts = [_finite_float(v, None) for v in value[:3]]
        if all(v is not None for v in parts):
            return tuple(max(0.0, min(1.0, float(v))) for v in parts)  # type: ignore[return-value]
    return None


def _normalise_key(name: Any) -> str:
    return str(name or "").strip().lower()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items() if k is not None}
    if hasattr(value, "is_a"):
        return {
            "type": _safe_is_a(value),
            "id": _safe_id(value),
            "name": str(_safe_attr(value, "Name", "") or ""),
        }
    return str(value)


def normalise_physics_type(value: Optional[str]) -> Optional[str]:
    if not value:
        return value
    value = str(value)
    if value == "dynamic":
        return "dynamic_free"
    return value


class IFCIndex:
    """Cached IFC facts used by conversion and the web UI."""

    def __init__(
        self,
        ifc_file: Any,
        *,
        config: Optional[Dict[str, Any]] = None,
        material_aliases: Optional[Dict[str, Sequence[str]]] = None,
        fallback_type_material: Optional[Dict[str, str]] = None,
        density_by_material: Optional[Dict[str, float]] = None,
        physics_presets: Optional[Dict[str, Dict[str, float]]] = None,
        collision_map: Optional[Dict[str, str]] = None,
    ):
        self.ifc_file = ifc_file
        self.config = config or {}
        self.material_aliases = material_aliases or {}
        self.fallback_type_material = fallback_type_material or {}
        self.density_by_material = density_by_material or {}
        self.physics_presets = physics_presets or {}
        self.collision_map = collision_map or {}

        self.schema_name = str(getattr(ifc_file, "schema", "") or "")
        self.schema = None
        self.unit_scale = 1.0
        self.style_by_name: Dict[str, MaterialInfo] = {}
        self.style_by_id: Dict[int, MaterialInfo] = {}
        self.type_counts: Dict[str, int] = {}
        self.type_groups: Dict[str, Dict[str, Any]] = {}
        self.product_ids: List[int] = []

    def build(self) -> "IFCIndex":
        self._load_schema()
        self._read_units()
        self._scan_styles()
        self._scan_products()
        return self

    def _load_schema(self) -> None:
        try:
            import ifcopenshell.ifcopenshell_wrapper as wrapper

            sid = getattr(self.ifc_file, "schema_identifier", None) or self.schema_name
            self.schema = wrapper.schema_by_name(sid)
        except Exception:
            self.schema = None

    def _read_units(self) -> None:
        try:
            import ifcopenshell.util.unit as unit_util

            self.unit_scale = float(unit_util.calculate_unit_scale(self.ifc_file))
        except Exception:
            self.unit_scale = 1.0

    def supertype_chain(self, type_name: str) -> List[str]:
        if not self.schema or not type_name:
            return []
        try:
            decl = self.schema.declaration_by_name(type_name)
            current = decl.supertype()
            chain = []
            while current:
                name = current.name()
                chain.append(name)
                current = current.supertype()
            return chain
        except Exception:
            return []

    def is_subtype_name(self, type_name: str, base_type: str) -> bool:
        if type_name == base_type:
            return True
        return base_type in self.supertype_chain(type_name)

    def is_a(self, element: Any, base_type: str) -> bool:
        try:
            return bool(element and element.is_a(base_type))
        except Exception:
            return self.is_subtype_name(_safe_is_a(element), base_type)

    def should_process(self, element: Any, include_spaces: bool = False) -> bool:
        if not element:
            return False
        et = _safe_is_a(element)
        if not et:
            return False
        for excluded in EXCLUDED_BASES:
            if self.is_a(element, excluded):
                return False
        if any(self.is_a(element, base) for base in SPATIAL_BASES):
            if include_spaces and (self.is_a(element, "IfcSpace") or self.is_a(element, "IfcSpatialZone")):
                return True
            return False
        return True

    def should_process_type(self, elem_type: str, include_spaces: bool = False) -> bool:
        if not elem_type:
            return False
        for excluded in EXCLUDED_BASES:
            if self.is_subtype_name(elem_type, excluded):
                return False
        if any(self.is_subtype_name(elem_type, base) for base in SPATIAL_BASES):
            return include_spaces and elem_type in ("IfcSpace", "IfcSpatialZone")
        return True

    def category_for(self, element_or_type: Any) -> Dict[str, str]:
        element = element_or_type if hasattr(element_or_type, "is_a") else None
        elem_type = _safe_is_a(element) if element else str(element_or_type or "")
        for base, info in CATEGORY_BASES.items():
            matches = self.is_a(element, base) if element else self.is_subtype_name(elem_type, base)
            if matches:
                return {"key": base, "parent": base, **info}
        parent = (self.supertype_chain(elem_type) or ["IfcProduct"])[0]
        return {
            "key": f"Other/{parent}",
            "parent": parent,
            "name": f"其他 / {parent.replace('Ifc', '')}",
            "icon": "□",
        }

    def _scan_styles(self) -> None:
        try:
            styles = self.ifc_file.by_type("IfcSurfaceStyle")
        except Exception:
            styles = []
        for style in styles:
            info = self.style_to_material_info(style, source="ifc_style")
            if info:
                if info.name:
                    self.style_by_name[_normalise_key(info.name)] = info
                if info.ifc_id:
                    self.style_by_id[info.ifc_id] = info

    def _scan_products(self) -> None:
        try:
            products = self.ifc_file.by_type("IfcProduct")
        except Exception:
            products = []

        include_spaces = bool(self.config.get("include_spaces", False))
        for element in products:
            if not self.should_process(element, include_spaces=include_spaces):
                continue
            et = _safe_is_a(element)
            self.type_counts[et] = self.type_counts.get(et, 0) + 1
            self.product_ids.append(_safe_id(element))
            group = self.type_groups.get(et)
            if not group:
                category = self.category_for(element)
                group = {
                    "type": et,
                    "cn_name": self.auto_display_name(et),
                    "category": category,
                    "count": 0,
                    "elements": [],
                    "sample_material": "",
                    "sample_color": None,
                    "storeys": set(),
                    "material_names": [],
                    "density": None,
                }
                self.type_groups[et] = group
            group["count"] += 1

            storey = self.get_storey_name(element) or ""
            if storey:
                group["storeys"].add(storey)

            names = self.collect_material_names(element)
            if names:
                if not group["sample_material"]:
                    group["sample_material"] = names[0]
                for name in names:
                    if name not in group["material_names"]:
                        group["material_names"].append(name)

            infos = self.material_infos_for_element(element, geometry=None)
            if infos and group["sample_color"] is None:
                group["sample_color"] = infos[0].diffuse_color
            if infos and not group["sample_material"]:
                group["sample_material"] = infos[0].name

            if group["density"] is None:
                density = self.get_declared_density(element)
                if density:
                    group["density"] = density

            if len(group["elements"]) < 20:
                gid = _safe_attr(element, "GlobalId", "")
                group["elements"].append({
                    "id": _safe_id(element),
                    "name": str(_safe_attr(element, "Name", "") or "(未命名)"),
                    "global_id": str(gid() if callable(gid) else gid or ""),
                    "storey": storey,
                    "material": names[0] if names else "",
                    "color": list(infos[0].diffuse_color) if infos else None,
                })

    def auto_display_name(self, ifc_type: str) -> str:
        name = str(ifc_type or "").replace("Ifc", "")
        name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
        name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", name)
        return name or "Unknown"

    def profile(self) -> Dict[str, Any]:
        categories = OrderedDict()
        for _, group in sorted(self.type_groups.items(), key=lambda item: -item[1]["count"]):
            category = group["category"]
            key = category["key"]
            if key not in categories:
                categories[key] = {
                    "name": category["name"],
                    "icon": category["icon"],
                    "parent": category["parent"],
                    "types": [],
                }
            categories[key]["types"].append(self.build_type_config(group))
        result = sorted(
            categories.values(),
            key=lambda c: -sum(t["count"] for t in c["types"]),
        )
        return {
            "schema": self.schema_name,
            "unit_scale": self.unit_scale,
            "categories": result,
            "total_types": sum(len(c["types"]) for c in result),
            "total_elements": sum(sum(t["count"] for t in c["types"]) for c in result),
        }

    def build_type_config(self, group: Dict[str, Any]) -> Dict[str, Any]:
        et = group["type"]
        material_type = self.infer_material_type(group.get("material_names") or [group.get("sample_material", "")], et)
        density = group.get("density") or self.density_by_material.get(material_type, self.density_by_material.get("default", 1000.0))
        preset = self.physics_presets.get(material_type, self.physics_presets.get("default", {}))
        return {
            "type": et,
            "cn_name": group.get("cn_name") or self.auto_display_name(et),
            "count": group["count"],
            "elements": group["elements"],
            "sample_material": group.get("sample_material", ""),
            "sample_color": group.get("sample_color"),
            "storeys": sorted(group.get("storeys", [])),
            "category_parent": group["category"].get("parent", ""),
            "defaults": {
                "material_type": material_type,
                "density": density,
                "physics_type": self.default_physics_type(et),
                "static_friction": preset.get("static_friction", 1.0),
                "dynamic_friction": preset.get("dynamic_friction", 0.8),
                "restitution": preset.get("restitution", 0.05),
                "collision_approximation": self.default_collision_approximation(et),
            },
        }

    def default_physics_type(self, elem_type: str) -> str:
        if self.is_subtype_name(elem_type, "IfcDoor") or self.is_subtype_name(elem_type, "IfcWindow"):
            return "kinematic"
        if self.is_subtype_name(elem_type, "IfcTransportElement"):
            return "kinematic"
        if (
            self.is_subtype_name(elem_type, "IfcFurnishingElement")
            or self.is_subtype_name(elem_type, "IfcDistributionElement")
            or self.is_subtype_name(elem_type, "IfcDistributionPort")
            or self.is_subtype_name(elem_type, "IfcDistributionControlElement")
            or self.is_subtype_name(elem_type, "IfcDistributionFlowElement")
        ):
            return "attached"
        return "static"

    def default_collision_approximation(self, elem_type: str) -> str:
        if elem_type in self.collision_map:
            return self.collision_map[elem_type]
        if self.is_subtype_name(elem_type, "IfcWall") or self.is_subtype_name(elem_type, "IfcSlab"):
            return "convexHull"
        if self.is_subtype_name(elem_type, "IfcColumn") or self.is_subtype_name(elem_type, "IfcBeam"):
            return "convexHull"
        if self.is_subtype_name(elem_type, "IfcDistributionElement"):
            return "convexHull"
        return "convexDecomposition"

    def infer_material_type(self, names: Iterable[str], elem_type: Optional[str] = None) -> str:
        for name in names:
            material_type = self._infer_material_type_from_name(name)
            if material_type != "default":
                return material_type
        if elem_type and elem_type in self.fallback_type_material:
            return self.fallback_type_material[elem_type]
        if elem_type:
            for known_type, material_type in self.fallback_type_material.items():
                if self.is_subtype_name(elem_type, known_type):
                    return material_type
        return "default"

    def _infer_material_type_from_name(self, name: Any) -> str:
        nl = _normalise_key(name)
        if not nl:
            return "default"
        nl_norm = re.sub(r"[\s,;/\\-]+", "_", nl)
        for material_type, aliases in self.material_aliases.items():
            if material_type in nl_norm:
                return material_type
            for alias in aliases:
                if str(alias).lower() in nl_norm:
                    return material_type
        return "default"

    def material_infos_for_element(self, element: Any, geometry: Any = None) -> List[MaterialInfo]:
        infos: List[MaterialInfo] = []

        geometry_infos = self.material_infos_from_geometry(geometry)
        if geometry_infos:
            infos.extend(geometry_infos)

        for style in self.get_element_styles(element):
            info = self.style_to_material_info(style, source="ifc_style")
            self._append_unique_material(infos, info)

        for material in self.get_material_entities(element):
            for style in self._styles_from_entity(material):
                info = self.style_to_material_info(style, name_hint=_safe_attr(material, "Name", None), source="material_definition")
                self._append_unique_material(infos, info)

        if not infos:
            for material in self.get_material_entities(element):
                name = _safe_attr(material, "Name", None)
                if name:
                    infos.append(MaterialInfo(
                        name=str(name),
                        diffuse_color=NEUTRAL_COLOR,
                        opacity=1.0,
                        transparency=0.0,
                        source="ifc_association",
                        ifc_id=_safe_id(material) or None,
                        material_type=self.infer_material_type([str(name)], _safe_is_a(element)),
                    ))

        if not infos:
            et = _safe_is_a(element)
            fallback_name = self.fallback_type_material.get(et, et or "default")
            infos.append(MaterialInfo(
                name=str(fallback_name or "default"),
                diffuse_color=NEUTRAL_COLOR,
                opacity=1.0,
                transparency=0.0,
                source="fallback_default",
                material_type=self.infer_material_type([str(fallback_name)], et),
            ))

        for info in infos:
            if not info.material_type or info.material_type == "default":
                info.material_type = self.infer_material_type([info.name], _safe_is_a(element))
            info.diffuse_color = self._clean_color(info.diffuse_color)
            info.transparency = _clamp01(info.transparency, 0.0)
            info.opacity = _clamp01(info.opacity, 1.0)
        return infos

    def material_infos_from_geometry(self, geometry: Any) -> List[MaterialInfo]:
        materials = _safe_attr(geometry, "materials", None)
        if not materials:
            return []
        infos = []
        source = "geometry_multi" if len(materials) > 1 else "geometry"
        for material in materials:
            name = _safe_attr(material, "name", None) or _safe_attr(material, "original_name", None) or "geometry_material"
            diffuse = _color_from_any(_safe_attr(material, "diffuse", None)) or NEUTRAL_COLOR
            specular = _color_from_any(_safe_attr(material, "specular", None))
            transparency = _clamp01(_safe_attr(material, "transparency", 0.0), 0.0)
            style_id = self._style_id_from_name(str(name))
            infos.append(MaterialInfo(
                name=str(name),
                diffuse_color=self._clean_color(diffuse),
                specular_color=specular,
                transparency=transparency,
                opacity=1.0 - transparency,
                source=source,
                ifc_id=style_id,
                style_id=style_id,
                material_type=self.infer_material_type([str(name)]),
            ))
        return infos

    def get_element_styles(self, element: Any) -> List[Any]:
        if not element_util:
            return []
        try:
            return list(element_util.get_styles(element) or [])
        except Exception:
            return []

    def get_material_entities(self, element: Any) -> List[Any]:
        materials: List[Any] = []
        if element_util:
            try:
                materials.extend(element_util.get_materials(element, should_inherit=True) or [])
            except Exception:
                pass
            try:
                material = element_util.get_material(element, should_inherit=True)
                if material:
                    materials.append(material)
            except Exception:
                pass
        materials.extend(self._materials_from_associations(element))

        result = []
        seen = set()
        for material in self._flatten_materials(materials):
            mid = _safe_id(material)
            key = mid or id(material)
            if key not in seen:
                seen.add(key)
                result.append(material)
        return result

    def _materials_from_associations(self, element: Any) -> List[Any]:
        found = []
        for source in (element, self.get_type_object(element)):
            if not source:
                continue
            for assoc in (_safe_attr(source, "HasAssociations", []) or []):
                if _safe_is_a(assoc, "IfcRelAssociatesMaterial"):
                    material = _safe_attr(assoc, "RelatingMaterial", None)
                    if material:
                        found.append(material)
        return found

    def _flatten_materials(self, materials: Iterable[Any]) -> List[Any]:
        result = []
        for material in materials:
            if not material:
                continue
            mt = _safe_is_a(material)
            if mt == "IfcMaterial":
                result.append(material)
            elif mt == "IfcMaterialList":
                result.extend(self._flatten_materials(_safe_attr(material, "Materials", []) or []))
            elif mt == "IfcMaterialLayerSetUsage":
                result.extend(self._flatten_materials([_safe_attr(material, "ForLayerSet", None)]))
            elif mt == "IfcMaterialLayerSet":
                result.extend(self._flatten_materials([_safe_attr(layer, "Material", None) for layer in (_safe_attr(material, "MaterialLayers", []) or [])]))
            elif mt == "IfcMaterialProfileSetUsage":
                result.extend(self._flatten_materials([_safe_attr(material, "ForProfileSet", None)]))
            elif mt == "IfcMaterialProfileSet":
                result.extend(self._flatten_materials([_safe_attr(profile, "Material", None) for profile in (_safe_attr(material, "MaterialProfiles", []) or [])]))
            elif mt == "IfcMaterialConstituentSet":
                result.extend(self._flatten_materials([_safe_attr(c, "Material", None) for c in (_safe_attr(material, "MaterialConstituents", []) or [])]))
            else:
                result.append(material)
        return result

    def collect_material_names(self, element: Any) -> List[str]:
        names = []
        for material in self.get_material_entities(element):
            name = _safe_attr(material, "Name", None)
            if name and str(name) not in names:
                names.append(str(name))
        return names

    def style_to_material_info(self, style: Any, name_hint: Any = None, source: str = "ifc_style") -> Optional[MaterialInfo]:
        if not style:
            return None
        st = _safe_is_a(style)
        if st == "IfcSurfaceStyle":
            style_name = _safe_attr(style, "Name", None) or name_hint
            texture_paths = self._texture_paths_from_entity(style)
            for item in (_safe_attr(style, "Styles", []) or []):
                info = self.style_to_material_info(item, name_hint=style_name, source=source)
                if info:
                    info.ifc_id = _safe_id(style) or info.ifc_id
                    info.style_id = _safe_id(style) or info.style_id
                    info.texture_paths = list(dict.fromkeys(info.texture_paths + texture_paths))
                    return info
            if texture_paths:
                return MaterialInfo(
                    name=str(style_name or f"{st}-{_safe_id(style)}"),
                    diffuse_color=NEUTRAL_COLOR,
                    opacity=1.0,
                    transparency=0.0,
                    source=source,
                    ifc_id=_safe_id(style) or None,
                    style_id=_safe_id(style) or None,
                    texture_paths=texture_paths,
                )
            return None
        if st == "IfcSurfaceStyleWithTextures":
            texture_paths = self._texture_paths_from_entity(style)
            if not texture_paths:
                return None
            return MaterialInfo(
                name=str(name_hint or f"{st}-{_safe_id(style)}"),
                diffuse_color=NEUTRAL_COLOR,
                opacity=1.0,
                transparency=0.0,
                source=source,
                ifc_id=_safe_id(style) or None,
                style_id=_safe_id(style) or None,
                texture_paths=texture_paths,
            )
        if st not in ("IfcSurfaceStyleRendering", "IfcSurfaceStyleShading"):
            return None
        color = _color_from_any(_safe_attr(style, "SurfaceColour", None)) or NEUTRAL_COLOR
        transparency = _clamp01(_safe_attr(style, "Transparency", 0.0), 0.0)
        specular = _color_from_any(_safe_attr(style, "SpecularColour", None))
        name = str(name_hint or _safe_attr(style, "Name", None) or f"{st}-{_safe_id(style)}")
        return MaterialInfo(
            name=name,
            diffuse_color=self._clean_color(color),
            specular_color=specular,
            transparency=transparency,
            opacity=1.0 - transparency,
            source=source,
            ifc_id=_safe_id(style) or None,
            style_id=_safe_id(style) or None,
            material_type=self.infer_material_type([name]),
            texture_paths=self._texture_paths_from_entity(style),
        )

    def _styles_from_entity(self, entity: Any, depth: int = 0) -> List[Any]:
        if not entity or depth > 6:
            return []
        st = _safe_is_a(entity)
        if st in ("IfcSurfaceStyle", "IfcSurfaceStyleRendering", "IfcSurfaceStyleShading"):
            return [entity]
        styles = []
        for attr_name in ("Styles", "StyledByItem", "Items", "Representations", "HasRepresentation"):
            for child in (_safe_attr(entity, attr_name, []) or []):
                styles.extend(self._styles_from_entity(child, depth + 1))
        return styles

    def _texture_paths_from_entity(self, entity: Any, depth: int = 0) -> List[str]:
        if not entity or depth > 6:
            return []
        paths = []
        st = _safe_is_a(entity)
        if st in ("IfcImageTexture", "IfcSurfaceTexture", "IfcBlobTexture", "IfcPixelTexture"):
            for attr_name in ("URLReference", "UrlReference", "Filename", "FileName"):
                value = _safe_attr(entity, attr_name, None)
                if value:
                    paths.append(str(value))
        for attr_name in ("Textures", "Styles", "Items", "Representations", "HasRepresentation"):
            for child in (_safe_attr(entity, attr_name, []) or []):
                paths.extend(self._texture_paths_from_entity(child, depth + 1))
        return list(dict.fromkeys(paths))

    def _append_unique_material(self, infos: List[MaterialInfo], info: Optional[MaterialInfo]) -> None:
        if not info:
            return
        key = (info.style_id, _normalise_key(info.name), tuple(round(v, 6) for v in info.diffuse_color), round(info.opacity, 6))
        for existing in infos:
            existing_key = (
                existing.style_id,
                _normalise_key(existing.name),
                tuple(round(v, 6) for v in existing.diffuse_color),
                round(existing.opacity, 6),
            )
            if existing_key == key:
                return
        infos.append(info)

    def _style_id_from_name(self, name: str) -> Optional[int]:
        match = re.search(r"-(\d+)$", name or "")
        return int(match.group(1)) if match else None

    def _clean_color(self, color: Tuple[float, float, float]) -> Tuple[float, float, float]:
        clean = []
        for component in color:
            value = _finite_float(component, 0.7)
            clean.append(max(0.0, min(1.0, value if value is not None else 0.7)))
        return tuple(clean)  # type: ignore[return-value]

    def get_type_object(self, element: Any) -> Any:
        if not element_util:
            return None
        try:
            return element_util.get_type(element)
        except Exception:
            return None

    def get_storey_name(self, element: Any) -> Optional[str]:
        container = self.get_container(element)
        while container:
            if self.is_a(container, "IfcBuildingStorey"):
                return str(_safe_attr(container, "Name", "") or "")
            container = self.get_container(container)
        return None

    def get_container(self, element: Any) -> Any:
        if element_util:
            try:
                return element_util.get_container(element)
            except Exception:
                pass
        try:
            for rel in (_safe_attr(element, "ContainedInStructure", []) or []):
                return _safe_attr(rel, "RelatingStructure", None)
        except Exception:
            pass
        return None

    def get_declared_density(self, element: Any) -> Optional[float]:
        if not element_util:
            return None
        try:
            psets = element_util.get_psets(element, should_inherit=True)
        except Exception:
            return None
        for props in psets.values():
            if not isinstance(props, dict):
                continue
            for key, value in props.items():
                norm = re.sub(r"[^a-z0-9]", "", str(key).lower())
                if norm in ("massdensity", "density", "volumetricmassdensity"):
                    density = _finite_float(value, None)
                    if density and density > 0:
                        return density
        return None

    def extract_metadata(self, element: Any) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {
            "StepId": _safe_id(element),
            "GlobalId": str(_safe_attr(element, "GlobalId", "") or ""),
            "Type": _safe_is_a(element),
            "Name": str(_safe_attr(element, "Name", "") or ""),
            "Description": str(_safe_attr(element, "Description", "") or ""),
            "ObjectType": str(_safe_attr(element, "ObjectType", "") or ""),
            "Tag": str(_safe_attr(element, "Tag", "") or ""),
            "PredefinedType": self.get_predefined_type(element) or "",
            "Storey": self.get_storey_name(element) or "",
            "Materials": self.collect_material_names(element),
            "Category": self.category_for(element),
        }
        container = self.get_container(element)
        if container:
            metadata["Container"] = {
                "StepId": _safe_id(container),
                "Type": _safe_is_a(container),
                "Name": str(_safe_attr(container, "Name", "") or ""),
                "GlobalId": str(_safe_attr(container, "GlobalId", "") or ""),
            }
        type_obj = self.get_type_object(element)
        if type_obj:
            metadata["TypeObject"] = {
                "StepId": _safe_id(type_obj),
                "Type": _safe_is_a(type_obj),
                "Name": str(_safe_attr(type_obj, "Name", "") or ""),
                "GlobalId": str(_safe_attr(type_obj, "GlobalId", "") or ""),
            }
        metadata["Layers"] = self.get_layer_names(element)
        metadata["Classifications"] = self.get_classifications(element)
        if element_util:
            try:
                metadata["Properties"] = element_util.get_psets(element, should_inherit=True)
            except Exception:
                metadata["Properties"] = {}
        return _json_safe(metadata)

    def metadata_json(self, element: Any) -> str:
        return json.dumps(self.extract_metadata(element), ensure_ascii=False, sort_keys=True)

    def get_predefined_type(self, element: Any) -> Optional[str]:
        if element_util:
            try:
                return element_util.get_predefined_type(element)
            except Exception:
                pass
        return _safe_attr(element, "PredefinedType", None)

    def get_layer_names(self, element: Any) -> List[str]:
        if not element_util:
            return []
        try:
            layers = element_util.get_layers(self.ifc_file, element) or []
        except Exception:
            return []
        result = []
        for layer in layers:
            name = _safe_attr(layer, "Name", None)
            if name:
                result.append(str(name))
        return result

    def get_classifications(self, element: Any) -> List[Dict[str, Any]]:
        result = []
        for source in (element, self.get_type_object(element)):
            if not source:
                continue
            for assoc in (_safe_attr(source, "HasAssociations", []) or []):
                if not _safe_is_a(assoc, "IfcRelAssociatesClassification"):
                    continue
                cls = _safe_attr(assoc, "RelatingClassification", None)
                if not cls:
                    continue
                result.append({
                    "type": _safe_is_a(cls),
                    "id": _safe_id(cls),
                    "name": str(_safe_attr(cls, "Name", "") or ""),
                    "identification": str(_safe_attr(cls, "Identification", "") or _safe_attr(cls, "ItemReference", "") or ""),
                    "location": str(_safe_attr(cls, "Location", "") or ""),
                })
        return result
