"""
IFC to USD Converter v7.1 — Isaac Sim Native Physics Structure
==============================================================

Author : Xiao_qiwen_Mr
Version: 7.1
"""

import os, sys, re, json, time, math
import numpy as np
from typing import Dict, List, Tuple, Optional, Set, Union
from datetime import datetime
from collections import Counter

# ── IFC ──────────────────────────────────────────────────────────────
try:
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.element
    HAS_IFCOPENSHELL = True
except ImportError:
    HAS_IFCOPENSHELL = False
    print("Warning: ifcopenshell not available.")

# ── USD ──────────────────────────────────────────────────────────────
try:
    from pxr import Usd, UsdGeom, UsdShade, UsdPhysics, Sdf, Gf, Vt
    HAS_USD = True
except ImportError:
    HAS_USD = False
    print("Warning: pxr (USD) not available.")

# ── PhysX extensions (optional — available inside Isaac Sim) ────────
try:
    from pxr import PhysxSchema
    HAS_PHYSX = True
except ImportError:
    HAS_PHYSX = False

from . import config
from .datatypes import ConversionStats, MaterialInfo
from .ifc_index import IFCIndex, normalise_physics_type


class IFCtoUSDConverter:

    # ─── Class-level data from config module ──────────────────────
    MATERIAL_VISUAL = config.MATERIAL_VISUAL
    MATERIAL_ALIASES = config.MATERIAL_ALIASES
    ELEMENT_TYPE_DEFAULT_MATERIAL = config.ELEMENT_TYPE_DEFAULT_MATERIAL
    DEFAULT_EXCLUDE = config.DEFAULT_EXCLUDE
    SPATIAL_KEYWORDS = config.SPATIAL_KEYWORDS
    STATIC_IFC_TYPES = config.STATIC_IFC_TYPES
    ATTACHED_IFC_TYPES = config.ATTACHED_IFC_TYPES
    FREESTANDING_KEYWORDS = config.FREESTANDING_KEYWORDS
    KINEMATIC_IFC_TYPES = config.KINEMATIC_IFC_TYPES
    MATERIAL_DENSITY = config.MATERIAL_DENSITY
    COLLISION_APPROXIMATION_MAP = config.COLLISION_APPROXIMATION_MAP
    PHYSICS_MATERIAL_PRESETS = config.PHYSICS_MATERIAL_PRESETS
    SEMANTIC_MAP = config.SEMANTIC_MAP

    # =================================================================
    # __init__
    # =================================================================

    def __init__(self, ifc_path: str, output_path: str = None,
                 config: Dict = None,
                 user_overrides: Dict = None):
        self.ifc_path = ifc_path
        self.output_path = (
            output_path
            or ifc_path.replace('.ifc', '_physics.usd')
                       .replace('.IFC', '_physics.usd')
        )
        self.config = config or {}
        self.user_overrides = user_overrides or {}

        self.ifc_file = None
        self.stage = None
        self.settings = None
        self.settings_fallback = None
        self.stats = ConversionStats()
        self.ifc_index: Optional[IFCIndex] = None
        self._ifc_color_map: Dict[str, Tuple[float, float, float]] = {}

        self.created_materials: Dict[str, str] = {}
        self.created_physics_materials: Dict[str, str] = {}
        self.processed_ids: Set[int] = set()
        self.used_prim_paths: Set[str] = set()

        self.element_prim_map: Dict[int, str] = {}
        self.storey_elements: Dict[str, List[str]] = {}

        # ── Visual config ────────────────────────────────────────
        self.verbose            = self.config.get('verbose', True)
        self.add_materials      = self.config.get('add_materials', True)
        self.up_axis            = self.config.get('up_axis', 'Z')
        self.meters_per_unit    = self.config.get('meters_per_unit', 1.0)
        self.process_decomposed = self.config.get('process_decomposed', True)
        self.exclude_types: Set[str] = set(
            self.config.get('exclude_types', self.DEFAULT_EXCLUDE))
        if self.config.get('include_spaces', False):
            self.exclude_types.discard('IfcSpace')
            self.exclude_types.discard('IfcSpatialZone')

        # ── Physics config ───────────────────────────────────────
        self.add_physics        = self.config.get('add_physics', True)
        self.physics_mode       = self.config.get('physics_mode', 'mixed')
        self.collision_approximation = self.config.get(
            'collision_approximation', 'convexDecomposition')
        self.default_density    = self.config.get('default_density', 1000.0)
        self.add_ground_plane   = self.config.get('add_ground_plane', True)
        self.ground_size        = self.config.get('ground_size', 200.0)
        self.enable_gravity     = self.config.get('enable_gravity', True)
        self.time_step          = self.config.get('physics_dt', 1.0 / 60.0)
        self.solver_type        = self.config.get('solver_type', 'TGS')
        self.min_mass           = self.config.get('min_mass', 0.1)
        self.max_mass           = self.config.get('max_mass', 10000.0)
        self.linear_damping     = self.config.get('linear_damping', 0.05)
        self.angular_damping    = self.config.get('angular_damping', 0.05)
        self.add_collision_groups = self.config.get(
            'add_collision_groups', False)
        self.add_semantic_labels = self.config.get(
            'add_semantic_labels', True)

    def _get_user_config(self, elem_type: str, key: str, default=None):
        """Check user_overrides for per-type or global config value."""
        if not self.user_overrides:
            return default
        type_cfg = self.user_overrides.get(elem_type, {})
        if key in type_cfg:
            return type_cfg[key]
        global_cfg = self.user_overrides.get('Global', {})
        if key in global_cfg:
            return global_cfg[key]
        return default

    # =================================================================
    # Safe helpers
    # =================================================================

    @staticmethod
    def _safe_id(element) -> int:
        try:
            v = getattr(element, 'id', None)
            if v is None:
                return 0
            return int(v()) if callable(v) else int(v)
        except Exception:
            return 0

    @staticmethod
    def _safe_is_a(element, type_name: str = None) -> Union[str, bool]:
        try:
            fn = getattr(element, 'is_a', None)
            if fn is None:
                return '' if type_name is None else False
            if callable(fn):
                return fn(type_name) if type_name else fn()
            return str(fn) == type_name if type_name else str(fn)
        except Exception:
            return '' if type_name is None else False

    @staticmethod
    def _safe_attr(obj, name: str, default=None):
        try:
            v = getattr(obj, name, default)
            return v if v is not None else default
        except Exception:
            return default

    @staticmethod
    def _safe_shape_id(shape) -> int:
        for chain in [('id',), ('data', 'id')]:
            try:
                o = shape
                for p in chain:
                    o = getattr(o, p)
                return int(o()) if callable(o) else int(o)
            except Exception:
                continue
        return 0

    # =================================================================
    # Logging
    # =================================================================

    def log(self, msg: str, level: str = "INFO"):
        if self.verbose or level in ("ERROR", "WARNING"):
            ts = datetime.now().strftime("%H:%M:%S")
            print(f"[{ts}] [{level}] {msg}")

    # =================================================================
    # Path / name sanitisation
    # =================================================================

    def _sanitize_name(self, name: str) -> str:
        if not name:
            return 'unnamed'
        buf = []
        for c in str(name):
            if c == '_' or (ord(c) < 128 and c.isalnum()):
                buf.append(c)
            else:
                buf.append('_')
        s = re.sub(r'_{2,}', '_', ''.join(buf)).strip('_')
        if not s:
            return 'unnamed'
        if s[0].isdigit():
            s = 'n' + s
        return s[:200].rstrip('_') or 'unnamed'

    def _validate_path(self, path: str) -> str:
        if not path:
            self.stats.invalid_paths_fixed += 1
            return '/World/Recovered/unnamed'
        path = path.replace('\x00', '')
        while '//' in path:
            path = path.replace('//', '/')
        if len(path) > 1:
            path = path.rstrip('/')
        if not path.startswith('/'):
            path = '/' + path
        parts = path.split('/')
        fixed = ['']
        for p in parts[1:]:
            if p:
                fixed.append(self._sanitize_name(p))
        path = '/'.join(fixed) if len(fixed) > 1 else '/World/Recovered/unnamed'
        if HAS_USD:
            sp = Sdf.Path(path)
            if not sp or sp.isEmpty:
                self.stats.invalid_paths_fixed += 1
                tok = self._sanitize_name(path.replace('/', '_'))
                path = f'/World/Recovered/{tok}'
                sp = Sdf.Path(path)
                if not sp or sp.isEmpty:
                    path = '/World/Recovered/unnamed'
        return path

    def _unique_path(self, base: str) -> str:
        base = self._validate_path(base)
        if base not in self.used_prim_paths:
            self.used_prim_paths.add(base)
            return base
        i = 1
        while True:
            c = f"{base}_{i}"
            if c not in self.used_prim_paths:
                self.used_prim_paths.add(c)
                return c
            i += 1

    def _safe_create_attr(self, prim, name: str, sdf_type, value) -> bool:
        parts = name.split(':')
        clean = [self._sanitize_name(p) for p in parts]
        if not all(clean):
            return False
        safe = ':'.join(clean)
        if '::' in safe or safe.startswith(':') or safe.endswith(':'):
            return False
        try:
            attr = prim.CreateAttribute(safe, sdf_type)
            if attr and attr.IsValid():
                attr.Set(value)
                return True
        except Exception:
            pass
        return False

    # =================================================================
    # Type filtering
    # =================================================================

    def _should_process(self, elem_type: str) -> bool:
        if not elem_type:
            return False
        if self.ifc_index:
            return self.ifc_index.should_process_type(
                elem_type,
                include_spaces=self.config.get('include_spaces', False))
        if elem_type in self.exclude_types:
            return False
        lower = elem_type.lower().replace('ifc', '')
        for kw in self.SPATIAL_KEYWORDS:
            if kw in lower:
                if kw == 'space' and 'spacer' in lower:
                    continue
                if kw == 'external' and 'spatial' not in lower:
                    continue
                return False
        return True

    def _should_process_element(self, element) -> bool:
        if self.ifc_index:
            return self.ifc_index.should_process(
                element,
                include_spaces=self.config.get('include_spaces', False))
        return self._should_process(self._safe_is_a(element))

    def _is_spatial_element(self, element) -> bool:
        for base in ['IfcSpace', 'IfcSpatialElement',
                     'IfcSpatialStructureElement', 'IfcSpatialZone',
                     'IfcExternalSpatialElement', 'IfcVirtualElement']:
            try:
                if self._safe_is_a(element, base):
                    return True
            except Exception:
                pass
        return False

    # =================================================================
    # Geometry settings
    # =================================================================

    @staticmethod
    def _try_set(settings, const_name, str_name, value):
        try:
            c = getattr(settings, const_name, None)
            if c is not None and not isinstance(c, bool):
                settings.set(c, value)
                return
        except Exception:
            pass
        try:
            settings.set(str_name, value)
        except Exception:
            pass

    @classmethod
    def _apply_settings(cls, settings, profile="primary"):
        pairs = {
            "primary": [
                ("USE_WORLD_COORDS",        "use-world-coords",        True),
                ("WELD_VERTICES",           "weld-vertices",           True),
                ("USE_BREP_DATA",           "use-brep-data",           True),
                ("SEW_SHELLS",              "sew-shells",              True),
                ("APPLY_DEFAULT_MATERIALS", "apply-default-materials", True),
            ],
            "fallback": [
                ("USE_WORLD_COORDS", "use-world-coords", True),
                ("WELD_VERTICES",    "weld-vertices",    False),
            ],
        }
        for cn, sn, v in pairs.get(profile, []):
            cls._try_set(settings, cn, sn, v)

    # =================================================================
    # Load IFC
    # =================================================================

    def load_ifc(self) -> bool:
        if not HAS_IFCOPENSHELL:
            self.log("ifcopenshell required", "ERROR")
            return False
        try:
            self.log(f"Loading: {self.ifc_path}")
            self.ifc_file = ifcopenshell.open(self.ifc_path)
            self.log(f"Schema: {self.ifc_file.schema}")
            self.settings = ifcopenshell.geom.settings()
            self._apply_settings(self.settings, "primary")
            self.settings_fallback = ifcopenshell.geom.settings()
            self._apply_settings(self.settings_fallback, "fallback")
            self.ifc_index = IFCIndex(
                self.ifc_file,
                config=self.config,
                material_aliases=self.MATERIAL_ALIASES,
                fallback_type_material=self.ELEMENT_TYPE_DEFAULT_MATERIAL,
                density_by_material=self.MATERIAL_DENSITY,
                physics_presets=self.PHYSICS_MATERIAL_PRESETS,
                collision_map=self.COLLISION_APPROXIMATION_MAP,
            ).build()
            if self.ifc_index.unit_scale > 0:
                self.meters_per_unit = self.ifc_index.unit_scale
            self._build_ifc_color_map()
            return True
        except Exception as e:
            self.log(f"Load error: {e}", "ERROR")
            return False

    # ╔══════════════════════════════════════════════════════════════╗
    # ║  Physics classification (unchanged from v7.0)              ║
    # ╚══════════════════════════════════════════════════════════════╝

    def _classify_physics_type(self, element) -> str:
        if not self.add_physics:
            return 'none'
        if self.physics_mode == 'all_static':
            return 'static'
        elif self.physics_mode == 'all_dynamic':
            return 'dynamic_free'

        et = self._safe_is_a(element)
        en = str(self._safe_attr(element, 'Name', '') or '').lower()
        combined = (et.lower() if et else '') + ' ' + en

        # 用户覆盖优先
        override = self._get_user_config(et, 'physics_type')
        if override:
            return normalise_physics_type(override) or 'static'

        if et in self.STATIC_IFC_TYPES:
            return 'static'
        if et in self.KINEMATIC_IFC_TYPES:
            return 'kinematic'
        if self.ifc_index:
            indexed_default = self.ifc_index.default_physics_type(et)
            if indexed_default in ('kinematic', 'attached'):
                return indexed_default
        for kw in self.FREESTANDING_KEYWORDS:
            if kw in combined:
                return 'dynamic_free'
        if et in self.ATTACHED_IFC_TYPES:
            return 'attached'
        if self.ifc_index and (
                self.ifc_index.is_a(element, 'IfcDistributionElement')
                or self.ifc_index.is_a(element, 'IfcFurnishingElement')
                or self.ifc_index.is_a(element, 'IfcDistributionPort')):
            return 'attached'
        if self._is_contained_in_structure(element):
            return 'attached'
        return 'static'

    def _is_contained_in_structure(self, element) -> bool:
        try:
            fills = self._safe_attr(element, 'FillsVoids', None)
            if fills:
                if isinstance(fills, (list, tuple)):
                    if len(fills) > 0:
                        return True
                else:
                    return True
        except Exception:
            pass
        try:
            for rel_name in ('ConnectedTo', 'ConnectedFrom'):
                connections = self._safe_attr(element, rel_name, None)
                if not connections:
                    continue
                for conn in connections:
                    other_attr = ('RelatedElement' if rel_name == 'ConnectedTo'
                                  else 'RelatingElement')
                    related = self._safe_attr(conn, other_attr)
                    if related:
                        rt = self._safe_is_a(related)
                        if rt in self.STATIC_IFC_TYPES:
                            return True
        except Exception:
            pass
        try:
            decomposed_by = self._safe_attr(element, 'Decomposes', None)
            if decomposed_by:
                for rel in decomposed_by:
                    parent = self._safe_attr(rel, 'RelatingObject')
                    if parent:
                        pt = self._safe_is_a(parent)
                        if pt in self.STATIC_IFC_TYPES:
                            return True
        except Exception:
            pass
        return False

    def _get_collision_approximation(self, elem_type: str) -> str:
        override = self._get_user_config(elem_type, 'collision_approximation')
        if override:
            return override
        return self.COLLISION_APPROXIMATION_MAP.get(
            elem_type, self.collision_approximation)

    def _get_element_storey(self, element) -> Optional[str]:
        try:
            contained = self._safe_attr(element,
                                        'ContainedInStructure', None)
            if contained:
                for rel in contained:
                    structure = self._safe_attr(rel, 'RelatingStructure')
                    if structure and self._safe_is_a(
                            structure, 'IfcBuildingStorey'):
                        sname = self._safe_attr(structure, 'Name', None)
                        if sname:
                            return str(sname)
        except Exception:
            pass
        return None

    # ╔══════════════════════════════════════════════════════════════╗
    # ║  v7.1 FIX-1: Material Detection (MAJOR IMPROVEMENT)       ║
    # ╚══════════════════════════════════════════════════════════════╝

    def _get_material_type(self, name: str,
                           element=None) -> str:
        if element is not None:
            override = self._get_user_config(
                self._safe_is_a(element), 'material_type')
            if override:
                return str(override)
        if not name:
            name = ''
        nl = name.lower()

        # ── Level 1: 直接匹配（用别名表的 key）──────────────────
        for mt in self.MATERIAL_ALIASES:
            if mt in nl:
                return mt
        if 'default' in nl:
            return 'default'

        # ── Level 2: 别名匹配 ───────────────────────────────────
        nl_norm = nl.replace('-', '_').replace(' ', '_').replace(',', '_')
        for mt, aliases in self.MATERIAL_ALIASES.items():
            for alias in aliases:
                if alias in nl_norm:
                    return mt

        # ── Level 3: 元素类型兜底 ───────────────────────────────
        if element is not None:
            et = self._safe_is_a(element)
            inferred = self.ELEMENT_TYPE_DEFAULT_MATERIAL.get(et)
            if inferred:
                return inferred

        return 'default'

    def _extract_ifc_material_names(self,
                                    element) -> List[str]:
        if self.ifc_index:
            return self.ifc_index.collect_material_names(element)
        names: List[str] = []

        def _add(n):
            if n and str(n).strip() and str(n) not in names:
                names.append(str(n))

        try:
            assocs = self._safe_attr(element, 'HasAssociations', [])
            for assoc in (assocs or []):
                if not self._safe_is_a(assoc, 'IfcRelAssociatesMaterial'):
                    continue
                rm = self._safe_attr(assoc, 'RelatingMaterial')
                if not rm:
                    continue
                rm_type = self._safe_is_a(rm)

                # ── IfcMaterial ──────────────────────────────────
                if rm_type == 'IfcMaterial':
                    _add(self._safe_attr(rm, 'Name'))

                # ── IfcMaterialList ──────────────────────────────
                elif rm_type == 'IfcMaterialList':
                    for m in (self._safe_attr(rm, 'Materials', []) or []):
                        _add(self._safe_attr(m, 'Name'))

                # ── IfcMaterialLayerSetUsage ─────────────────────
                elif rm_type == 'IfcMaterialLayerSetUsage':
                    ls = self._safe_attr(rm, 'ForLayerSet')
                    if ls:
                        _add(self._safe_attr(ls, 'LayerSetName'))
                        for layer in (self._safe_attr(
                                ls, 'MaterialLayers', []) or []):
                            mat = self._safe_attr(layer, 'Material')
                            if mat:
                                _add(self._safe_attr(mat, 'Name'))

                # ── IfcMaterialLayerSet ──────────────────────────
                elif rm_type == 'IfcMaterialLayerSet':
                    _add(self._safe_attr(rm, 'LayerSetName'))
                    for layer in (self._safe_attr(
                            rm, 'MaterialLayers', []) or []):
                        mat = self._safe_attr(layer, 'Material')
                        if mat:
                            _add(self._safe_attr(mat, 'Name'))

                # ── IfcMaterialProfileSetUsage (IFC4) ────────────
                elif rm_type == 'IfcMaterialProfileSetUsage':
                    ps = self._safe_attr(rm, 'ForProfileSet')
                    if ps:
                        _add(self._safe_attr(ps, 'Name'))
                        for prof in (self._safe_attr(
                                ps, 'MaterialProfiles', []) or []):
                            mat = self._safe_attr(prof, 'Material')
                            if mat:
                                _add(self._safe_attr(mat, 'Name'))

                # ── IfcMaterialConstituentSet (IFC4) ─────────────
                elif rm_type == 'IfcMaterialConstituentSet':
                    _add(self._safe_attr(rm, 'Name'))
                    for c in (self._safe_attr(
                            rm, 'MaterialConstituents', []) or []):
                        mat = self._safe_attr(c, 'Material')
                        if mat:
                            _add(self._safe_attr(mat, 'Name'))

                # ── 兜底：尝试直接取 Name ────────────────────────
                else:
                    _add(self._safe_attr(rm, 'Name'))

        except Exception:
            pass

        return names

    def _resolve_materials(self, geometry,
                           element) -> Tuple[List[MaterialInfo], str]:
        if self.ifc_index:
            infos = self.ifc_index.material_infos_for_element(
                element, geometry=geometry)
            names = [i.name for i in infos]
            override = self._get_user_config(
                self._safe_is_a(element), 'material_type')
            if override:
                material_type = str(override)
            else:
                material_type = self.ifc_index.infer_material_type(
                    names, self._safe_is_a(element))
            if material_type == 'default':
                material_type = self._get_material_type(
                    names[0] if names else '', element)
            source = infos[0].source if infos else 'fallback_default'
            if len(infos) > 1 and source == 'geometry':
                source = 'geometry_multi'
            self.stats.material_source_stats[source] = \
                self.stats.material_source_stats.get(source, 0) + 1
            return infos, material_type

        mat_info = None
        material_type = 'default'
        source = 'fallback_default'

        geo_mat = self._material_from_geometry(geometry)
        if geo_mat:
            mat_info = geo_mat
            mt = self._get_material_type(geo_mat.name, element)
            if mt != 'default':
                material_type = mt
                source = 'geometry'

        ifc_names = self._extract_ifc_material_names(element)
        for ifc_name in ifc_names:
            mt = self._get_material_type(ifc_name, element)
            if mt != 'default' and material_type == 'default':
                material_type = mt
                source = ('ifc_layer'
                          if len(ifc_names) > 1
                          else 'ifc_association')
            if mat_info is None or mat_info.diffuse_color == (0.7, 0.7, 0.7):
                ifc_color = self._get_ifc_color(ifc_name)
                if ifc_color:
                    if mat_info is None:
                        mat_info = MaterialInfo(name=ifc_name)
                    mat_info.name = ifc_name
                    mat_info.diffuse_color = ifc_color

        if material_type == 'default':
            et = self._safe_is_a(element)
            inferred = self.ELEMENT_TYPE_DEFAULT_MATERIAL.get(et)
            if inferred:
                material_type = inferred
                source = 'element_type_infer'

        if mat_info is None:
            mat_info = self._material_from_element(element)

        self.stats.material_source_stats[source] = \
            self.stats.material_source_stats.get(source, 0) + 1

        return [mat_info], material_type

    def _resolve_material_type(self, geometry,
                               element) -> Tuple[MaterialInfo, str]:
        infos, material_type = self._resolve_materials(geometry, element)
        return infos[0], material_type

    # ─── Mass estimation (unchanged) ─────────────────────────────

    @staticmethod
    def _compute_mesh_volume(vertices: np.ndarray,
                             face_indices: np.ndarray) -> float:
        try:
            n_faces = len(face_indices) // 3
            if n_faces == 0:
                return -1.0
            volume = 0.0
            for i in range(n_faces):
                i0 = face_indices[i * 3]
                i1 = face_indices[i * 3 + 1]
                i2 = face_indices[i * 3 + 2]
                if (i0 >= len(vertices) or i1 >= len(vertices)
                        or i2 >= len(vertices)):
                    continue
                v0 = vertices[i0]
                v1 = vertices[i1]
                v2 = vertices[i2]
                volume += np.dot(v0, np.cross(v1, v2)) / 6.0
            return abs(volume)
        except Exception:
            return -1.0

    def _estimate_mass(self, vertices: np.ndarray,
                       face_indices: np.ndarray,
                       material_type: str,
                       elem_type: str = '',
                       element=None) -> float:
        volume = self._compute_mesh_volume(vertices, face_indices)
        if volume <= 1e-10 or not np.isfinite(volume):
            try:
                mn = vertices.min(axis=0)
                mx = vertices.max(axis=0)
                dims = mx - mn
                volume = float(dims[0] * dims[1] * dims[2]) * 0.35
            except Exception:
                volume = 0.001
        # 用户覆盖密度
        density_override = self._get_user_config(elem_type, 'density')
        if density_override:
            density = float(density_override)
        elif self.ifc_index and element is not None:
            declared = self.ifc_index.get_declared_density(element)
            density = (float(declared) if declared
                       else self.MATERIAL_DENSITY.get(
                           material_type, self.default_density))
        else:
            density = self.MATERIAL_DENSITY.get(
                material_type, self.default_density)
        mass = volume * density
        return max(self.min_mass, min(self.max_mass, mass))

    # ─── Physics scene / ground (unchanged) ──────────────────────

    def _create_physics_scene(self):
        if not self.add_physics:
            return
        scene_path = '/World/PhysicsScene'
        physics_scene = UsdPhysics.Scene.Define(self.stage, scene_path)
        if self.up_axis.upper() == 'Z':
            physics_scene.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
        else:
            physics_scene.CreateGravityDirectionAttr(Gf.Vec3f(0, -1, 0))
        physics_scene.CreateGravityMagnitudeAttr(9.81)
        if HAS_PHYSX:
            try:
                physx_scene = PhysxSchema.PhysxSceneAPI.Apply(
                    physics_scene.GetPrim())
                physx_scene.CreateTimeStepsPerSecondAttr(
                    int(1.0 / self.time_step))
                physx_scene.CreateSolverTypeAttr(self.solver_type)
                physx_scene.CreateEnableGPUDynamicsAttr(True)
                physx_scene.CreateBroadphaseTypeAttr("GPU")
                physx_scene.CreateGpuCollisionStackSizeAttr(67108864)
                self.log("  PhysX scene extensions applied")
            except Exception as e:
                self.log(f"  PhysX extensions skipped: {e}", "DEBUG")
        self.log(f"Physics scene created: gravity=9.81, "
                 f"dt={self.time_step}s")

    def _create_ground_plane(self):
        if not self.add_ground_plane or not self.add_physics:
            return
        gp_path = '/World/GroundPlane'
        UsdGeom.Xform.Define(self.stage, gp_path)

        col_path = f'{gp_path}/Collision'
        col_mesh = UsdGeom.Mesh.Define(self.stage, col_path)
        hs = self.ground_size / 2.0
        thickness = 0.1
        verts = [
            Gf.Vec3f(-hs, -hs, -thickness), Gf.Vec3f( hs, -hs, -thickness),
            Gf.Vec3f( hs,  hs, -thickness), Gf.Vec3f(-hs,  hs, -thickness),
            Gf.Vec3f(-hs, -hs,  0),         Gf.Vec3f( hs, -hs,  0),
            Gf.Vec3f( hs,  hs,  0),         Gf.Vec3f(-hs,  hs,  0),
        ]
        faces_idx = [
            0,1,2,3, 4,7,6,5, 0,4,5,1, 2,6,7,3, 0,3,7,4, 1,5,6,2,
        ]
        col_mesh.CreatePointsAttr(Vt.Vec3fArray(verts))
        col_mesh.CreateFaceVertexCountsAttr(Vt.IntArray([4] * 6))
        col_mesh.CreateFaceVertexIndicesAttr(Vt.IntArray(faces_idx))
        col_mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
        col_mesh.CreateExtentAttr([
            Gf.Vec3f(-hs, -hs, -thickness), Gf.Vec3f(hs, hs, 0)])
        col_prim = col_mesh.GetPrim()
        UsdPhysics.CollisionAPI.Apply(col_prim)
        mc = UsdPhysics.MeshCollisionAPI.Apply(col_prim)
        mc.CreateApproximationAttr('none')
        if HAS_PHYSX:
            try:
                pc = PhysxSchema.PhysxCollisionAPI.Apply(col_prim)
                pc.CreateContactOffsetAttr(0.02)
                pc.CreateRestOffsetAttr(0.0)
            except Exception:
                pass

        vis_path = f'{gp_path}/Visual'
        vis_mesh = UsdGeom.Mesh.Define(self.stage, vis_path)
        vis_verts = [
            Gf.Vec3f(-hs, -hs, 0), Gf.Vec3f(hs, -hs, 0),
            Gf.Vec3f(hs, hs, 0),   Gf.Vec3f(-hs, hs, 0),
        ]
        vis_mesh.CreatePointsAttr(Vt.Vec3fArray(vis_verts))
        vis_mesh.CreateFaceVertexCountsAttr(Vt.IntArray([4]))
        vis_mesh.CreateFaceVertexIndicesAttr(Vt.IntArray([0, 1, 2, 3]))
        vis_mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
        vis_mesh.CreateDoubleSidedAttr(True)
        vis_mesh.CreateExtentAttr([
            Gf.Vec3f(-hs, -hs, 0), Gf.Vec3f(hs, hs, 0)])

        phys_mat_path = '/World/PhysicsMaterials/GroundMaterial'
        phys_mat = UsdShade.Material.Define(self.stage, phys_mat_path)
        pma = UsdPhysics.MaterialAPI.Apply(phys_mat.GetPrim())
        pma.CreateStaticFrictionAttr(1.2)
        pma.CreateDynamicFrictionAttr(1.0)
        pma.CreateRestitutionAttr(0.05)
        if HAS_PHYSX:
            try:
                pxm = PhysxSchema.PhysxMaterialAPI.Apply(
                    phys_mat.GetPrim())
                pxm.CreateFrictionCombineModeAttr("average")
                pxm.CreateRestitutionCombineModeAttr("average")
            except Exception:
                pass
        binding_api = UsdShade.MaterialBindingAPI.Apply(col_prim)
        binding_api.Bind(phys_mat,
                         UsdShade.Tokens.weakerThanDescendants, "physics")

        vis_mat_path = '/World/Looks/GroundMaterial'
        vis_mat = UsdShade.Material.Define(self.stage, vis_mat_path)
        shader = UsdShade.Shader.Define(self.stage,
                                        f'{vis_mat_path}/Shader')
        shader.CreateIdAttr("UsdPreviewSurface")
        shader.CreateInput("diffuseColor",
                           Sdf.ValueTypeNames.Color3f).Set(
                               Gf.Vec3f(0.4, 0.4, 0.4))
        shader.CreateInput("roughness",
                           Sdf.ValueTypeNames.Float).Set(0.8)
        vis_mat.CreateSurfaceOutput().ConnectToSource(
            shader.ConnectableAPI(), "surface")
        UsdShade.MaterialBindingAPI(vis_mesh.GetPrim()).Bind(vis_mat)

        self.log(f"Ground plane created: {self.ground_size}m × "
                 f"{self.ground_size}m")

    # ─── Physics material creation ───────────────────────────────

    def _get_or_create_physics_material(
            self, material_type: str,
            elem_type: str = '') -> Optional[str]:
        if not self.add_physics:
            return None

        # 检查用户是否为此元素类型定义了自定义摩擦系数
        sf = self._get_user_config(elem_type, 'static_friction')
        df = self._get_user_config(elem_type, 'dynamic_friction')
        re = self._get_user_config(elem_type, 'restitution')
        has_custom = sf is not None or df is not None or re is not None

        if has_custom:
            mat_key = f"{material_type}_custom_{elem_type}"
        else:
            mat_key = material_type

        if mat_key in self.created_physics_materials:
            return self.created_physics_materials[mat_key]

        preset = self.PHYSICS_MATERIAL_PRESETS.get(
            material_type, self.PHYSICS_MATERIAL_PRESETS['default'])
        sn = self._sanitize_name(f"PhysMat_{mat_key}")
        mp = self._validate_path(f"/World/PhysicsMaterials/{sn}")
        phys_mat = UsdShade.Material.Define(self.stage, mp)
        pma = UsdPhysics.MaterialAPI.Apply(phys_mat.GetPrim())
        pma.CreateStaticFrictionAttr(
            float(sf) if sf is not None else preset['static_friction'])
        pma.CreateDynamicFrictionAttr(
            float(df) if df is not None else preset['dynamic_friction'])
        pma.CreateRestitutionAttr(
            float(re) if re is not None else preset['restitution'])
        if HAS_PHYSX:
            try:
                pxm = PhysxSchema.PhysxMaterialAPI.Apply(
                    phys_mat.GetPrim())
                pxm.CreateFrictionCombineModeAttr("average")
                pxm.CreateRestitutionCombineModeAttr("average")
            except Exception:
                pass
        self.created_physics_materials[mat_key] = mp
        self.stats.physics_materials_created += 1
        return mp

    # ─── Apply physics APIs ──────────────────────────────────────

    def _apply_rigid_body_to_xform(self, xform_prim, element,
                                   vertices, face_indices,
                                   material_type):
        physics_type = self._classify_physics_type(element)
        self.stats.physics_classification[physics_type] = \
            self.stats.physics_classification.get(physics_type, 0) + 1

        if physics_type == 'none':
            self.stats.no_physics += 1
            return
        if physics_type == 'dynamic_free':
            rb = UsdPhysics.RigidBodyAPI.Apply(xform_prim)
            rb.CreateRigidBodyEnabledAttr(True)
            if HAS_PHYSX:
                try:
                    prb = PhysxSchema.PhysxRigidBodyAPI.Apply(xform_prim)
                    prb.CreateLinearDampingAttr(self.linear_damping)
                    prb.CreateAngularDampingAttr(self.angular_damping)
                    prb.CreateSleepThresholdAttr(0.005)
                    prb.CreateStabilizationThresholdAttr(0.001)
                    prb.CreateEnableGyroscopicForcesAttr(True)
                except Exception:
                    pass
            mass = self._estimate_mass(vertices, face_indices,
                                       material_type,
                                       elem_type=self._safe_is_a(element),
                                       element=element)
            mass_api = UsdPhysics.MassAPI.Apply(xform_prim)
            mass_api.CreateMassAttr(mass)
            self.stats.dynamic_bodies += 1
        elif physics_type == 'kinematic':
            rb = UsdPhysics.RigidBodyAPI.Apply(xform_prim)
            rb.CreateRigidBodyEnabledAttr(True)
            rb.CreateKinematicEnabledAttr(True)
            if HAS_PHYSX:
                try:
                    prb = PhysxSchema.PhysxRigidBodyAPI.Apply(xform_prim)
                    prb.CreateLinearDampingAttr(0.0)
                    prb.CreateAngularDampingAttr(0.0)
                except Exception:
                    pass
            self.stats.kinematic_bodies += 1
        elif physics_type == 'attached':
            self.stats.attached_colliders += 1
        else:
            self.stats.static_colliders += 1

    def _apply_collision_to_mesh(self, col_prim, elem_type,
                                 material_type):
        UsdPhysics.CollisionAPI.Apply(col_prim)
        mc = UsdPhysics.MeshCollisionAPI.Apply(col_prim)
        approx = self._get_collision_approximation(elem_type)
        mc.CreateApproximationAttr(approx)
        if HAS_PHYSX:
            try:
                pc = PhysxSchema.PhysxCollisionAPI.Apply(col_prim)
                pc.CreateContactOffsetAttr(0.02)
                pc.CreateRestOffsetAttr(0.001)
            except Exception:
                pass
        phys_mat_path = self._get_or_create_physics_material(
            material_type, elem_type)
        if phys_mat_path:
            try:
                phys_mat = UsdShade.Material.Get(
                    self.stage, phys_mat_path)
                if phys_mat:
                    binding = UsdShade.MaterialBindingAPI.Apply(col_prim)
                    binding.Bind(
                        phys_mat,
                        UsdShade.Tokens.weakerThanDescendants,
                        "physics")
            except Exception:
                pass

    # ─── Semantic labels ─────────────────────────────────────────

    def _add_semantic_label(self, prim, element, physics_type):
        if not self.add_semantic_labels:
            return
        et = self._safe_is_a(element)
        semantic_class = self.SEMANTIC_MAP.get(et, 'object')
        self._safe_create_attr(
            prim, "semantics:Semantics:params:semanticType",
            Sdf.ValueTypeNames.String, "class")
        self._safe_create_attr(
            prim, "semantics:Semantics:params:semanticData",
            Sdf.ValueTypeNames.String, semantic_class)
        if physics_type == 'dynamic_free':
            self._safe_create_attr(
                prim, "isaac:interactable",
                Sdf.ValueTypeNames.Bool, True)
        if physics_type == 'kinematic':
            self._safe_create_attr(
                prim, "isaac:articulated",
                Sdf.ValueTypeNames.Bool, True)
        if physics_type in ('static', 'attached'):
            self._safe_create_attr(
                prim, "isaac:navigation_obstacle",
                Sdf.ValueTypeNames.Bool, True)

    # ─── Stage creation ──────────────────────────────────────────

    def create_stage(self) -> bool:
        if not HAS_USD:
            self.log("pxr required", "ERROR")
            return False
        try:
            self.log(f"Creating stage: {self.output_path}")
            self.stage = Usd.Stage.CreateNew(self.output_path)
            if self.up_axis.upper() == 'Z':
                UsdGeom.SetStageUpAxis(self.stage, UsdGeom.Tokens.z)
            else:
                UsdGeom.SetStageUpAxis(self.stage, UsdGeom.Tokens.y)
            UsdGeom.SetStageMetersPerUnit(self.stage, self.meters_per_unit)
            root = UsdGeom.Xform.Define(self.stage, '/World')
            self.stage.SetDefaultPrim(root.GetPrim())
            UsdGeom.Scope.Define(self.stage, '/World/Looks')
            rp = root.GetPrim()
            self._safe_create_attr(
                rp, "ifc:SourceFile", Sdf.ValueTypeNames.String,
                os.path.basename(self.ifc_path))
            self._safe_create_attr(
                rp, "ifc:Schema", Sdf.ValueTypeNames.String,
                self.ifc_file.schema if self.ifc_file else "Unknown")
            self._safe_create_attr(
                rp, "ifc:ConversionDate", Sdf.ValueTypeNames.String,
                datetime.now().isoformat())
            self._safe_create_attr(
                rp, "ifc:ConverterVersion", Sdf.ValueTypeNames.String,
                "7.2")
            self._safe_create_attr(
                rp, "ifc:UnitScaleToMeters", Sdf.ValueTypeNames.Double,
                float(self.meters_per_unit))
            if self.add_physics:
                UsdGeom.Scope.Define(self.stage,
                                     '/World/PhysicsMaterials')
                self._create_physics_scene()
                self._create_ground_plane()
            return True
        except Exception as e:
            self.log(f"Stage error: {e}", "ERROR")
            return False

    # ─── Visual material helpers ─────────────────────────────────

    def _extract_color(self, color_val):
        if color_val is None:
            return None
        for attrs in [('Red', 'Green', 'Blue'), ('r', 'g', 'b')]:
            if all(hasattr(color_val, a) for a in attrs):
                try:
                    vals = []
                    for a in attrs:
                        v = getattr(color_val, a)
                        vals.append(float(v() if callable(v) else v))
                    return tuple(vals)
                except Exception:
                    pass
        if isinstance(color_val, (tuple, list)) and len(color_val) >= 3:
            try:
                return tuple(float(x) for x in color_val[:3])
            except Exception:
                pass
        return None

    # ─── IfcSurfaceStyle color extraction ────────────────────────

    def _build_ifc_color_map(self):
        """Scan all IfcSurfaceStyle in the IFC file and build name→color map."""
        if self.ifc_index:
            self._ifc_color_map = {
                name: info.diffuse_color
                for name, info in self.ifc_index.style_by_name.items()
            }
            return
        if not self.ifc_file:
            return
        try:
            for ss in self.ifc_file.by_type('IfcSurfaceStyle'):
                name = self._safe_attr(ss, 'Name')
                if not name:
                    continue
                name = str(name).strip().lower()
                for style_item in (self._safe_attr(ss, 'Styles', []) or []):
                    if style_item is None:
                        continue
                    try:
                        st = self._safe_is_a(style_item)
                        if st not in ('IfcSurfaceStyleRendering',
                                      'IfcSurfaceStyleShading'):
                            continue
                        color = self._safe_attr(style_item, 'SurfaceColour')
                        if color is None:
                            continue
                        r = float(color.Red() if callable(color.Red) else color.Red)
                        g = float(color.Green() if callable(color.Green) else color.Green)
                        b = float(color.Blue() if callable(color.Blue) else color.Blue)
                        self._ifc_color_map[name] = (r, g, b)
                    except Exception:
                        pass
        except Exception:
            pass

    def _get_ifc_color(self, material_name: str) -> Optional[Tuple[float, float, float]]:
        if not material_name:
            return None
        return self._ifc_color_map.get(str(material_name).strip().lower())

    def _material_from_geometry(self, geometry) -> Optional[MaterialInfo]:
        mats = self._safe_attr(geometry, 'materials', None)
        if not mats:
            return None
        for mat in mats:
            info = MaterialInfo()
            if self._safe_attr(mat, 'has_diffuse', True):
                c = self._extract_color(self._safe_attr(mat, 'diffuse'))
                if c:
                    info.diffuse_color = c
            if self._safe_attr(mat, 'has_specular', True):
                sc = self._extract_color(self._safe_attr(mat, 'specular'))
                if sc:
                    info.specular_color = sc
            if self._safe_attr(mat, 'has_transparency', True):
                tv = self._safe_attr(mat, 'transparency')
                if tv is not None:
                    try:
                        tv = float(tv)
                        if math.isfinite(tv):
                            info.transparency = max(0.0, min(1.0, tv))
                            info.opacity = 1.0 - info.transparency
                    except Exception:
                        pass
            mn = (self._safe_attr(mat, 'name')
                  or self._safe_attr(mat, 'original_name'))
            if mn:
                info.name = str(mn)
            return info
        return None

    def _material_from_element(self, element) -> MaterialInfo:
        info = MaterialInfo()
        ifc_names = self._extract_ifc_material_names(element)
        if ifc_names:
            info.name = ifc_names[0]
            # 尝试从 IfcSurfaceStyle 取颜色
            ifc_color = self._get_ifc_color(ifc_names[0])
            if ifc_color:
                info.diffuse_color = ifc_color
            # 透明度：从 IfcSurfaceStyleRendering 提取
            self._try_extract_transparency(element, info)
        else:
            en = str(self._safe_attr(element, 'Name', '') or '').lower()
            if 'glass' in en or 'window' in en:
                info.transparency = 0.8
                info.opacity = 0.2
        return info

    def _try_extract_transparency(self, element, info: MaterialInfo):
        """Try to extract transparency from IfcSurfaceStyleRendering."""
        try:
            for assoc in (self._safe_attr(element, 'HasAssociations', []) or []):
                if not self._safe_is_a(assoc, 'IfcRelAssociatesMaterial'):
                    continue
                rm = self._safe_attr(assoc, 'RelatingMaterial')
                if not rm:
                    continue
                reps = self._safe_attr(rm, 'HasRepresentation', []) or []
                for rep in reps:
                    if not self._safe_is_a(rep, 'IfcMaterialDefinitionRepresentation'):
                        continue
                    for styled in (self._safe_attr(rep, 'Representations', []) or []):
                        if not self._safe_is_a(styled, 'IfcStyledItem'):
                            continue
                        for style in (self._safe_attr(styled, 'Styles', []) or []):
                            if self._safe_is_a(style, 'IfcSurfaceStyleRendering'):
                                tv = self._safe_attr(style, 'Transparency')
                                if tv is not None:
                                    try:
                                        tr = float(tv() if callable(tv) else tv)
                                        if math.isfinite(tr):
                                            info.transparency = max(0.0, min(1.0, tr))
                                            info.opacity = 1.0 - info.transparency
                                    except Exception:
                                        pass
        except Exception:
            pass

    def _create_visual_material(self, mat_info: MaterialInfo) -> str:
        sn = self._sanitize_name(mat_info.name)
        opacity = getattr(mat_info, 'opacity', 1.0)
        if mat_info.transparency > 0 and opacity == 1.0:
            opacity = 1.0 - mat_info.transparency
        ck = (f"{sn}_{mat_info.diffuse_color[0]:.3f}_"
              f"{mat_info.diffuse_color[1]:.3f}_"
              f"{mat_info.diffuse_color[2]:.3f}_"
              f"{opacity:.3f}")
        if ck in self.created_materials:
            return self.created_materials[ck]
        mp = self._validate_path(f"/World/Looks/{sn}")
        bp = mp
        ctr = 1
        while self.stage.GetPrimAtPath(mp).IsValid():
            mp = self._validate_path(f"{bp}_{ctr}")
            ctr += 1
        material = UsdShade.Material.Define(self.stage, mp)
        shader_path = self._validate_path(f"{mp}/Shader")
        shader = UsdShade.Shader.Define(self.stage, shader_path)
        shader.CreateIdAttr("UsdPreviewSurface")
        shader.CreateInput("diffuseColor",
                           Sdf.ValueTypeNames.Color3f).Set(
                               Gf.Vec3f(*mat_info.diffuse_color))
        shader.CreateInput("metallic",
                           Sdf.ValueTypeNames.Float).Set(mat_info.metallic)
        shader.CreateInput("roughness",
                           Sdf.ValueTypeNames.Float).Set(mat_info.roughness)
        if mat_info.specular_color:
            shader.CreateInput("specularColor",
                               Sdf.ValueTypeNames.Color3f).Set(
                                   Gf.Vec3f(*mat_info.specular_color))
        if opacity < 1.0:
            shader.CreateInput("opacity",
                               Sdf.ValueTypeNames.Float).Set(opacity)
        if getattr(mat_info, 'texture_paths', None):
            self._safe_create_attr(
                material.GetPrim(), "ifc:TexturePaths",
                Sdf.ValueTypeNames.String,
                json.dumps(mat_info.texture_paths, ensure_ascii=False))
        material.CreateSurfaceOutput().ConnectToSource(
            shader.ConnectableAPI(), "surface")
        self.created_materials[ck] = mp
        self.stats.materials_created += 1
        return mp

    def _get_material_ids(self, geometry, face_count: int) -> List[int]:
        ids = self._safe_attr(geometry, 'material_ids', None)
        if ids is None:
            return []
        try:
            ids = [int(v) for v in ids]
        except Exception:
            return []
        return ids if len(ids) == face_count else []

    def _apply_display_primvars(self, mesh, material_infos: List[MaterialInfo],
                                material_ids: List[int], face_count: int):
        if not material_infos:
            return
        try:
            if (material_ids and len(material_ids) == face_count
                    and len(set(material_ids)) > 1):
                colors = []
                opacities = []
                for mid in material_ids:
                    info = material_infos[mid] if 0 <= mid < len(material_infos) else material_infos[0]
                    colors.append(Gf.Vec3f(*info.diffuse_color))
                    opacities.append(float(getattr(info, 'opacity', 1.0)))
                mesh.CreateDisplayColorPrimvar(
                    UsdGeom.Tokens.uniform).Set(Vt.Vec3fArray(colors))
                mesh.CreateDisplayOpacityPrimvar(
                    UsdGeom.Tokens.uniform).Set(Vt.FloatArray(opacities))
            else:
                info = material_infos[0]
                mesh.CreateDisplayColorPrimvar(
                    UsdGeom.Tokens.constant).Set(
                        Vt.Vec3fArray([Gf.Vec3f(*info.diffuse_color)]))
                mesh.CreateDisplayOpacityPrimvar(
                    UsdGeom.Tokens.constant).Set(
                        Vt.FloatArray([float(getattr(info, 'opacity', 1.0))]))
        except Exception:
            pass

    def _bind_visual_materials(self, mesh, mesh_path: str,
                               material_infos: List[MaterialInfo],
                               material_ids: List[int], face_count: int):
        if not material_infos or not self.add_materials:
            return
        material_paths = []
        for info in material_infos:
            material_paths.append(self._create_visual_material(info))

        mesh_prim = mesh.GetPrim()
        fallback = UsdShade.Material.Get(self.stage, material_paths[0])
        if fallback:
            UsdShade.MaterialBindingAPI(mesh_prim).Bind(fallback)

        if not material_ids or len(set(material_ids)) <= 1:
            return

        try:
            by_material: Dict[int, List[int]] = {}
            for face_idx, mat_idx in enumerate(material_ids):
                if 0 <= mat_idx < len(material_paths):
                    by_material.setdefault(mat_idx, []).append(face_idx)
            for mat_idx, face_indices in by_material.items():
                subset_path = self._validate_path(
                    f"{mesh_path}/MaterialSubset_{mat_idx}")
                subset = UsdGeom.Subset.Define(self.stage, subset_path)
                subset.CreateElementTypeAttr('face')
                subset.CreateFamilyNameAttr('materialBind')
                subset.CreateIndicesAttr(Vt.IntArray(face_indices))
                material = UsdShade.Material.Get(
                    self.stage, material_paths[mat_idx])
                if material:
                    UsdShade.MaterialBindingAPI(
                        subset.GetPrim()).Bind(material)
        except Exception as e:
            self.log(f"  Material subset binding skipped: {e}", "DEBUG")

    # ─── Metadata ────────────────────────────────────────────────

    def _add_metadata(self, prim, element):
        if not prim.IsValid():
            return
        gid = self._safe_attr(element, 'GlobalId')
        if gid:
            self._safe_create_attr(
                prim, "ifc:GlobalId",
                Sdf.ValueTypeNames.String, str(gid))
        self._safe_create_attr(
            prim, "ifc:Type",
            Sdf.ValueTypeNames.String, self._safe_is_a(element))
        nm = self._safe_attr(element, 'Name')
        if nm:
            self._safe_create_attr(
                prim, "ifc:Name",
                Sdf.ValueTypeNames.String, str(nm))
        if self.ifc_index:
            try:
                metadata = self.ifc_index.extract_metadata(element)
                scalar_map = {
                    "ifc:StepId": ("StepId", Sdf.ValueTypeNames.Int),
                    "ifc:Description": ("Description", Sdf.ValueTypeNames.String),
                    "ifc:ObjectType": ("ObjectType", Sdf.ValueTypeNames.String),
                    "ifc:Tag": ("Tag", Sdf.ValueTypeNames.String),
                    "ifc:PredefinedType": ("PredefinedType", Sdf.ValueTypeNames.String),
                    "ifc:Storey": ("Storey", Sdf.ValueTypeNames.String),
                }
                for attr_name, (key, sdf_type) in scalar_map.items():
                    value = metadata.get(key)
                    if value not in (None, ""):
                        self._safe_create_attr(prim, attr_name, sdf_type, value)
                if metadata.get("Materials"):
                    self._safe_create_attr(
                        prim, "ifc:Materials",
                        Sdf.ValueTypeNames.String,
                        json.dumps(metadata["Materials"], ensure_ascii=False))
                if metadata.get("Layers"):
                    self._safe_create_attr(
                        prim, "ifc:Layers",
                        Sdf.ValueTypeNames.String,
                        json.dumps(metadata["Layers"], ensure_ascii=False))
                self._safe_create_attr(
                    prim, "ifc:MetadataJSON",
                    Sdf.ValueTypeNames.String,
                    json.dumps(metadata, ensure_ascii=False, sort_keys=True))
            except Exception as e:
                self.log(f"  Metadata enrichment skipped: {e}", "DEBUG")
        try:
            psets = ifcopenshell.util.element.get_psets(element)
            for psn, props in psets.items():
                if not isinstance(props, dict):
                    continue
                san_psn = self._sanitize_name(psn)
                for pn, pv in props.items():
                    if pv is None or pn == 'id':
                        continue
                    san_pn = self._sanitize_name(pn)
                    if san_psn == 'unnamed' and san_pn == 'unnamed':
                        continue
                    an = f"ifc:{san_psn}:{san_pn}"
                    if isinstance(pv, bool):
                        self._safe_create_attr(
                            prim, an, Sdf.ValueTypeNames.Bool, pv)
                    elif isinstance(pv, int):
                        self._safe_create_attr(
                            prim, an, Sdf.ValueTypeNames.Int, pv)
                    elif isinstance(pv, float):
                        self._safe_create_attr(
                            prim, an, Sdf.ValueTypeNames.Double, pv)
                    else:
                        self._safe_create_attr(
                            prim, an, Sdf.ValueTypeNames.String,
                            str(pv))
        except Exception:
            pass

    # ─── Geometry extraction ─────────────────────────────────────

    def _create_shape(self, element):
        for s in [self.settings, self.settings_fallback]:
            if s is None:
                continue
            try:
                shape = ifcopenshell.geom.create_shape(s, element)
                if shape and hasattr(shape, 'geometry'):
                    v = self._safe_attr(shape.geometry, 'verts', [])
                    if v is not None and len(v) > 0:
                        return shape
            except Exception:
                pass
        try:
            minimal = ifcopenshell.geom.settings()
            shape = ifcopenshell.geom.create_shape(minimal, element)
            if shape and hasattr(shape, 'geometry'):
                v = self._safe_attr(shape.geometry, 'verts', [])
                if v is not None and len(v) > 0:
                    return shape
        except Exception:
            pass
        return None

    def _compute_normals(self, mesh, vertices, face_indices):
        try:
            nf = len(face_indices) // 3
            normals = []
            for i in range(nf):
                i0 = face_indices[i * 3]
                i1 = face_indices[i * 3 + 1]
                i2 = face_indices[i * 3 + 2]
                if (i0 >= len(vertices) or i1 >= len(vertices)
                        or i2 >= len(vertices)):
                    normals.extend([Gf.Vec3f(0, 0, 1)] * 3)
                    continue
                v0, v1, v2 = vertices[i0], vertices[i1], vertices[i2]
                n = np.cross(v1 - v0, v2 - v0)
                ln = np.linalg.norm(n)
                n = n / ln if ln > 1e-10 else np.array([0., 0., 1.])
                gn = Gf.Vec3f(float(n[0]), float(n[1]), float(n[2]))
                normals.extend([gn, gn, gn])
            if normals:
                mesh.CreateNormalsAttr(Vt.Vec3fArray(normals))
                mesh.SetNormalsInterpolation(UsdGeom.Tokens.faceVarying)
        except Exception:
            pass

    def _build_element_prim(self, parent_path, geometry,
                        element) -> Optional[str]:
        verts_raw = geometry.verts
        faces_raw = geometry.faces
        if len(verts_raw) == 0 or len(faces_raw) == 0:
            return None

        vertices = np.array(verts_raw, dtype=np.float64).reshape(-1, 3)
        face_indices = np.array(faces_raw, dtype=np.int32)

        if not np.all(np.isfinite(vertices)):
            self.stats.warnings.append(
                f"NaN/Inf vertices in #{self._safe_id(element)}")
            return None

        eid = self._safe_id(element)
        et = self._safe_is_a(element)
        ename = self._sanitize_name(
            str(self._safe_attr(element, 'Name')
                or f"Element_{eid}"))

        bbox_min = vertices.min(axis=0)
        bbox_max = vertices.max(axis=0)
        center = (bbox_min + bbox_max) / 2.0
        local_verts = vertices - center

        local_min = local_verts.min(axis=0)
        local_max = local_verts.max(axis=0)

        xform_path = self._unique_path(
            self._validate_path(f"{parent_path}/{ename}_{eid}"))
        xform = UsdGeom.Xform.Define(self.stage, xform_path)
        xform_prim = xform.GetPrim()

        xform.AddTranslateOp().Set(
            Gf.Vec3d(float(center[0]),
                    float(center[1]),
                    float(center[2])))

        points = Vt.Vec3fArray(
            [Gf.Vec3f(float(v[0]), float(v[1]), float(v[2]))
            for v in local_verts])
        fc = len(face_indices) // 3
        fvc = Vt.IntArray([3] * fc)
        fvi = Vt.IntArray([int(i) for i in face_indices])
        extent = [
            Gf.Vec3f(float(local_min[0]), float(local_min[1]),
                    float(local_min[2])),
            Gf.Vec3f(float(local_max[0]), float(local_max[1]),
                    float(local_max[2]))]

        vis_path = f"{xform_path}/Visual"
        vis_mesh = UsdGeom.Mesh.Define(self.stage, vis_path)
        vis_mesh.CreatePointsAttr(points)
        vis_mesh.CreateFaceVertexCountsAttr(fvc)
        vis_mesh.CreateFaceVertexIndicesAttr(fvi)
        vis_mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
        vis_mesh.CreateDoubleSidedAttr(True)
        vis_mesh.CreateExtentAttr(extent)
        self._compute_normals(vis_mesh, local_verts, face_indices)
        vis_mesh.CreatePurposeAttr(UsdGeom.Tokens.default_)

        material_infos, material_type = self._resolve_materials(
            geometry, element)
        material_ids = self._get_material_ids(geometry, fc)
        self._apply_display_primvars(
            vis_mesh, material_infos, material_ids, fc)
        self._bind_visual_materials(
            vis_mesh, vis_path, material_infos, material_ids, fc)

        if self.add_physics:
            col_path = f"{xform_path}/Collision"
            col_mesh = UsdGeom.Mesh.Define(self.stage, col_path)
            col_mesh.CreatePointsAttr(points)
            col_mesh.CreateFaceVertexCountsAttr(fvc)
            col_mesh.CreateFaceVertexIndicesAttr(fvi)
            col_mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
            col_mesh.CreateExtentAttr(extent)
            col_mesh.CreatePurposeAttr(UsdGeom.Tokens.guide)
            self._apply_collision_to_mesh(
                col_mesh.GetPrim(), et, material_type)

        if self.add_physics:
            self._apply_rigid_body_to_xform(
                xform_prim, element, vertices, face_indices,
                material_type)

        self._add_metadata(xform_prim, element)

        physics_type = self._classify_physics_type(element)
        self._safe_create_attr(
            xform_prim, "physics:classification",
            Sdf.ValueTypeNames.String, physics_type)
        self._safe_create_attr(
            xform_prim, "physics:materialType",
            Sdf.ValueTypeNames.String, material_type)
        self._safe_create_attr(
            xform_prim, "ifc:PivotWorldPos",
            Sdf.ValueTypeNames.Double3,
            Gf.Vec3d(float(center[0]),
                    float(center[1]),
                    float(center[2])))

        self._add_semantic_label(xform_prim, element, physics_type)

        if et not in self.stats.type_physics_map:
            self.stats.type_physics_map[et] = {}
        self.stats.type_physics_map[et][physics_type] = \
            self.stats.type_physics_map[et].get(physics_type, 0) + 1

        self.element_prim_map[eid] = xform_path
        storey = self._get_element_storey(element)
        if storey:
            if storey not in self.storey_elements:
                self.storey_elements[storey] = []
            self.storey_elements[storey].append(xform_path)

        return xform_path

    def _convert_element(self, element, parent_path,
                         pre_shape=None) -> Optional[str]:
        eid = self._safe_id(element)
        if eid in self.processed_ids:
            return None

        et = self._safe_is_a(element)
        en = self._safe_attr(element, 'Name', '')

        if not self._should_process_element(element):
            self.stats.skipped_elements += 1
            self.stats.spatial_filtered += 1
            self.stats.filtered_types[et] = \
                self.stats.filtered_types.get(et, 0) + 1
            return None
        if self._is_spatial_element(element):
            self.stats.skipped_elements += 1
            self.stats.spatial_filtered += 1
            self.stats.filtered_types[et or 'Unknown'] = \
                self.stats.filtered_types.get(et or 'Unknown', 0) + 1
            return None

        try:
            geometry = None
            if pre_shape is not None:
                geometry = (pre_shape.geometry
                            if hasattr(pre_shape, 'geometry') else None)
            if geometry is None:
                shape = self._create_shape(element)
                if shape is not None:
                    geometry = shape.geometry

            if geometry is None:
                if self.process_decomposed:
                    if self._convert_decomposed(element, parent_path):
                        self.processed_ids.add(eid)
                        return parent_path
                reason = (f"#{eid} {et} '{en}' — "
                          f"no geometry (create_shape returned None)")
                self.stats.skip_reasons.append(reason)
                self.log(f"  SKIP: {reason}", "DEBUG")
                self.stats.skipped_elements += 1
                return None

            verts = self._safe_attr(geometry, 'verts', [])
            faces = self._safe_attr(geometry, 'faces', [])
            if (not verts or not faces
                    or len(verts) == 0 or len(faces) == 0):
                if self.process_decomposed:
                    if self._convert_decomposed(element, parent_path):
                        self.processed_ids.add(eid)
                        return parent_path
                reason = (f"#{eid} {et} '{en}' — "
                          f"empty geometry (verts={len(verts or [])}, "
                          f"faces={len(faces or [])})")
                self.stats.skip_reasons.append(reason)
                self.log(f"  SKIP: {reason}", "DEBUG")
                self.stats.skipped_elements += 1
                return None

            result = self._build_element_prim(
                parent_path, geometry, element)
            if result:
                self.processed_ids.add(eid)
                self.stats.converted_elements += 1
                return result
            else:
                reason = (f"#{eid} {et} '{en}' — "
                          f"build_element_prim returned None "
                          f"(invalid vertices?)")
                self.stats.skip_reasons.append(reason)
                self.log(f"  SKIP: {reason}", "DEBUG")
                self.stats.skipped_elements += 1
                return None

        except RuntimeError as e:
            emsg = str(e)
            if "Representation is NULL" in emsg or "Failed" in emsg:
                if self.process_decomposed:
                    if self._convert_decomposed(element, parent_path):
                        self.processed_ids.add(eid)
                        return parent_path
                reason = (f"#{eid} {et} '{en}' — "
                          f"RuntimeError: {emsg[:80]}")
                self.stats.skip_reasons.append(reason)
                self.stats.skipped_elements += 1
            else:
                self.stats.failed_elements += 1
                self.stats.errors.append(str(e))
            return None
        except Exception as e:
            self.stats.failed_elements += 1
            self.stats.errors.append(str(e))
            return None

    # ─── Decomposed ──────────────────────────────────────────────

    def _convert_decomposed(self, element, parent_path) -> bool:
        eid = self._safe_id(element)
        et = self._safe_is_a(element)
        if (self._is_spatial_element(element)
                and et not in ('IfcElementAssembly', 'IfcCurtainWall',
                               'IfcRoof', 'IfcStair', 'IfcRamp')):
            return False
        ename = self._sanitize_name(
            str(self._safe_attr(element, 'Name')
                or f"Assembly_{eid}"))
        asm_path = self._unique_path(
            self._validate_path(f"{parent_path}/{ename}_{eid}"))
        subs = []
        for rel_attr in ('IsDecomposedBy', 'ContainsElements'):
            rels = self._safe_attr(element, rel_attr, None)
            if rels:
                for rel in rels:
                    children_attr = ('RelatedObjects'
                                     if rel_attr == 'IsDecomposedBy'
                                     else 'RelatedElements')
                    children = self._safe_attr(rel, children_attr, [])
                    if children:
                        subs.extend(children)
        if not subs:
            return False
        UsdGeom.Xform.Define(self.stage, asm_path)
        converted = False
        for sub in subs:
            sid = self._safe_id(sub)
            if sid in self.processed_ids:
                continue
            sub_type = self._safe_is_a(sub)
            if not self._should_process_element(sub):
                continue
            if self._is_spatial_element(sub):
                continue
            r = self._convert_element(sub, asm_path)
            if r:
                converted = True
                self.stats.element_types[sub_type] = \
                    self.stats.element_types.get(sub_type, 0) + 1
                self.stats.decomposed_converted += 1
        return converted

    # ─── Collision groups ────────────────────────────────────────

    def _setup_collision_groups(self):
        if not self.add_collision_groups or not self.add_physics:
            return
        if not self.storey_elements:
            return
        self.log("Setting up collision groups by storey...")
        UsdGeom.Scope.Define(self.stage, '/World/CollisionGroups')
        for storey_name, element_paths in self.storey_elements.items():
            sn = self._sanitize_name(storey_name)
            gp = f"/World/CollisionGroups/{sn}"
            try:
                cg = UsdPhysics.CollisionGroup.Define(self.stage, gp)
                include_rel = cg.GetCollidersCollectionAPI()
                if include_rel:
                    for ep in element_paths:
                        col_path = f"{ep}/Collision"
                        prim = self.stage.GetPrimAtPath(col_path)
                        if prim.IsValid():
                            try:
                                include_rel.GetIncludesRel().AddTarget(
                                    Sdf.Path(col_path))
                            except Exception:
                                pass
                self.stats.collision_groups_created += 1
            except Exception as e:
                self.log(f"  Collision group {sn} failed: {e}",
                         "DEBUG")
        self.log(f"  Created {self.stats.collision_groups_created} "
                 f"collision groups")

    # ─── Processing phases ───────────────────────────────────────

    def _ensure_group(self, elem_type, groups):
        if elem_type in groups:
            return groups[elem_type]
        gn = self._sanitize_name(elem_type.replace('Ifc', ''))
        gp = self._validate_path(f"/World/{gn}")
        if not self.stage.GetPrimAtPath(gp).IsValid():
            UsdGeom.Xform.Define(self.stage, gp)
        groups[elem_type] = gp
        return gp

    @staticmethod
    def _iter_next(it):
        try:
            return it.next()
        except Exception:
            return False

    def _create_iterator(self):
        try:
            import multiprocessing
            nc = multiprocessing.cpu_count()
        except Exception:
            nc = 1
        for args in [(self.settings, self.ifc_file, nc),
                     (self.settings, self.ifc_file)]:
            try:
                it = ifcopenshell.geom.iterator(*args)
                return it
            except Exception:
                continue
        return None

    def _phase1_iterator(self):
        it = self._create_iterator()
        if it is None:
            self.log("Iterator unavailable", "WARNING")
            return
        try:
            ok = it.initialize()
        except Exception as e:
            self.log(f"Iterator init failed: {e}", "WARNING")
            return
        if not ok:
            self.log("Iterator empty", "WARNING")
            return
        groups = {}
        count = 0
        t0 = time.time()
        while True:
            try:
                shape = it.get()
            except Exception:
                if not self._iter_next(it):
                    break
                continue
            eid = self._safe_shape_id(shape)
            if eid <= 0 or eid in self.processed_ids:
                if not self._iter_next(it):
                    break
                continue
            try:
                element = self.ifc_file.by_id(eid)
            except Exception:
                if not self._iter_next(it):
                    break
                continue
            et = self._safe_is_a(element)
            if not self._should_process_element(element):
                self.stats.spatial_filtered += 1
                self.stats.filtered_types[et] = \
                    self.stats.filtered_types.get(et, 0) + 1
                if not self._iter_next(it):
                    break
                continue
            gp = self._ensure_group(et, groups)
            self.stats.total_elements += 1
            r = self._convert_element(element, gp, pre_shape=shape)
            if r:
                self.stats.iterator_converted += 1
                self.stats.element_types[et] = \
                    self.stats.element_types.get(et, 0) + 1
            count += 1
            if count % 200 == 0:
                self.log(f"  Iterator: {count} processed "
                         f"({time.time() - t0:.1f}s)")
            if not self._iter_next(it):
                break
        self.log(f"Phase 1: {count} examined, "
                 f"{self.stats.iterator_converted} converted "
                 f"({time.time() - t0:.1f}s)")

    def _phase2_individual(self):
        try:
            products = self.ifc_file.by_type('IfcProduct')
        except Exception:
            return
        remaining = []
        for p in products:
            pid = self._safe_id(p)
            if pid in self.processed_ids:
                continue
            et = self._safe_is_a(p)
            if not self._should_process_element(p):
                self.stats.spatial_filtered += 1
                self.stats.filtered_types[et or 'Unknown'] = \
                    self.stats.filtered_types.get(
                        et or 'Unknown', 0) + 1
                continue
            remaining.append(p)
        if not remaining:
            return
        self.log(f"Phase 2: {len(remaining)} remaining elements...")
        groups = {}
        t0 = time.time()
        before = self.stats.converted_elements
        for idx, elem in enumerate(remaining):
            et = self._safe_is_a(elem)
            gp = self._ensure_group(et, groups)
            self.stats.total_elements += 1
            r = self._convert_element(elem, gp)
            if r:
                self.stats.fallback_converted += 1
                self.stats.element_types[et] = \
                    self.stats.element_types.get(et, 0) + 1
            if (idx + 1) % 200 == 0:
                self.log(f"  Fallback: {idx + 1}/{len(remaining)}")
        added = self.stats.converted_elements - before
        self.log(f"Phase 2: +{added} elements "
                 f"({time.time() - t0:.1f}s)")

    def _phase3_decomposed(self):
        if not self.process_decomposed:
            return
        atypes = ['IfcElementAssembly', 'IfcCurtainWall', 'IfcRoof',
                  'IfcStair', 'IfcRamp', 'IfcBuildingElementProxy']
        groups = {}
        before = self.stats.converted_elements
        for atype in atypes:
            try:
                elems = self.ifc_file.by_type(atype)
            except Exception:
                continue
            for elem in elems:
                eid = self._safe_id(elem)
                if eid in self.processed_ids:
                    continue
                et = self._safe_is_a(elem)
                if not self._should_process_element(elem):
                    continue
                gp = self._ensure_group(et, groups)
                self._convert_decomposed(elem, gp)
        added = self.stats.converted_elements - before
        self.log(f"Phase 3: +{added} decomposed elements")

    # ─── Save ────────────────────────────────────────────────────

    def save(self):
        if not self.stage:
            return
        self.log(f"Saving: {self.output_path}")
        ext = os.path.splitext(self.output_path)[1].lower()
        if ext == '.usda':
            self.stage.GetRootLayer().Export(self.output_path)
        elif ext in ('.usd', '.usdc'):
            usda_tmp = self.output_path + '.tmp.usda'
            try:
                self.stage.GetRootLayer().Export(usda_tmp)
                tmp_stage = Usd.Stage.Open(usda_tmp)
                tmp_stage.GetRootLayer().Export(self.output_path)
                tmp_stage = None
                os.remove(usda_tmp)
            except Exception:
                usda_final = (os.path.splitext(self.output_path)[0]
                              + '.usda')
                if os.path.exists(usda_tmp):
                    os.replace(usda_tmp, usda_final)
                    self.output_path = usda_final
        else:
            try:
                self.stage.GetRootLayer().Export(self.output_path)
            except Exception as e:
                self.log(f"Save error: {e}", "ERROR")

    def convert(self) -> ConversionStats:
        t0 = time.time()
        self.log("=" * 70)
        self.log("IFC → USD Converter v7.1 (Strategy A — 3-Fix Update)")
        self.log(f"  Physics:    {'ON' if self.add_physics else 'OFF'}")
        self.log(f"  Mode:       {self.physics_mode}")
        self.log(f"  Collision:  {self.collision_approximation}")
        self.log(f"  Strategy:   A (attached → static)")
        self.log(f"  Semantics:  "
                 f"{'ON' if self.add_semantic_labels else 'OFF'}")
        self.log("=" * 70)

        if not self.load_ifc():
            return self.stats
        if not self.create_stage():
            return self.stats

        self.log("=" * 60)
        self.log("PHASE 1: Geometry iterator")
        self.log("=" * 60)
        self._phase1_iterator()

        self.log("=" * 60)
        self.log("PHASE 2: Individual fallback")
        self.log("=" * 60)
        self._phase2_individual()

        self.log("=" * 60)
        self.log("PHASE 3: Decomposed assemblies")
        self.log("=" * 60)
        self._phase3_decomposed()

        if self.add_collision_groups:
            self.log("=" * 60)
            self.log("PHASE 4: Collision groups")
            self.log("=" * 60)
            self._setup_collision_groups()

        self.save()
        self.stats.conversion_time = time.time() - t0
        self._summary()
        return self.stats

    def _summary(self):
        s = self.stats
        self.log("=" * 70)
        self.log("CONVERSION SUMMARY (v7.1)")
        self.log("=" * 70)
        self.log(f"Total examined:          {s.total_elements}")
        self.log(f"Converted:               {s.converted_elements}")
        self.log(f"  ├─ Iterator:           {s.iterator_converted}")
        self.log(f"  ├─ Fallback:           {s.fallback_converted}")
        self.log(f"  └─ Decomposed:         {s.decomposed_converted}")
        self.log(f"Skipped:                 {s.skipped_elements}")
        self.log(f"Failed:                  {s.failed_elements}")
        self.log(f"Visual materials:        {s.materials_created}")

        if self.add_physics:
            self.log(f"─── Physics (Strategy A) ───")
            self.log(f"Physics materials:       "
                     f"{s.physics_materials_created}")

            if s.physics_materials_created > 0:
                self.log(f"  Physics material types created:")
                for pm_name in sorted(
                        self.created_physics_materials.keys()):
                    preset = self.PHYSICS_MATERIAL_PRESETS.get(
                        pm_name, {})
                    sf = preset.get('static_friction', '?')
                    df = preset.get('dynamic_friction', '?')
                    re_ = preset.get('restitution', '?')
                    self.log(f"    • {pm_name:12s}  "
                             f"μs={sf}  μd={df}  e={re_}")

            self.log(f"Static colliders:        {s.static_colliders}")
            self.log(f"Attached (→static):      {s.attached_colliders}")
            self.log(f"Dynamic bodies:          {s.dynamic_bodies}")
            self.log(f"Kinematic bodies:        {s.kinematic_bodies}")
            self.log(f"No physics:              {s.no_physics}")

            total_c = (s.static_colliders + s.attached_colliders
                       + s.dynamic_bodies + s.kinematic_bodies)
            if total_c > 0:
                self.log(f"── Physics Type Breakdown ──")
                for pt, cnt in sorted(
                        s.physics_classification.items(),
                        key=lambda x: -x[1]):
                    pct = cnt / total_c * 100
                    label = {
                        'static':
                            'Static (structural)',
                        'attached':
                            'Attached (static, no separation)',
                        'dynamic_free':
                            'Dynamic (freestanding)',
                        'kinematic':
                            'Kinematic (animatable)',
                        'none':
                            'No physics',
                    }.get(pt, pt)
                    self.log(f"  {label}: {cnt} ({pct:.1f}%)")

        if any(v > 0 for v in s.material_source_stats.values()):
            self.log(f"── Material Source Stats ──")
            SOURCE_LABELS = {
                'geometry':           'Geometry material name',
                'geometry_multi':     'Geometry per-face materials',
                'ifc_style':          'IFC styled item',
                'material_definition':'IFC material definition style',
                'ifc_association':    'IFC material association',
                'ifc_layer':          'IFC material layer (deep)',
                'type_inherited':     'Inherited type material',
                'element_type_infer': 'Element type inference',
                'fallback_default':   'Fallback (default)',
            }
            for src, cnt in sorted(s.material_source_stats.items(),
                                   key=lambda x: -x[1]):
                if cnt > 0:
                    label = SOURCE_LABELS.get(src, src)
                    self.log(f"  {label}: {cnt}")

        if s.spatial_filtered:
            self.log(f"Spatial filtered:        {s.spatial_filtered}")
        if s.collision_groups_created:
            self.log(f"Collision groups:        "
                     f"{s.collision_groups_created}")

        if s.type_physics_map:
            self.log("-" * 50)
            self.log("Converted element types (with physics breakdown):")
            sorted_types = sorted(
                s.type_physics_map.items(),
                key=lambda x: sum(x[1].values()),
                reverse=True)
            for et, phys_dict in sorted_types:
                total = sum(phys_dict.values())
                details = []
                TAG = {
                    'static': '',
                    'attached': '',
                    'dynamic_free': '',
                    'kinematic': '',
                    'none': '',
                }
                for pt in ['static', 'attached', 'dynamic_free',
                           'kinematic', 'none']:
                    if pt in phys_dict:
                        details.append(
                            f"{TAG.get(pt,'')}{phys_dict[pt]}")
                detail_str = ' '.join(details)
                self.log(f"  {et}: {total}  [{detail_str}]")

        if s.skip_reasons:
            self.log("-" * 50)
            self.log(f"Skipped elements ({len(s.skip_reasons)} "
                     f"with reasons):")
            for reason in s.skip_reasons[:20]:
                self.log(f"  {reason}")
            if len(s.skip_reasons) > 20:
                self.log(f"  ... and {len(s.skip_reasons) - 20} more")

        if s.filtered_types:
            self.log("-" * 50)
            self.log("Filtered types (excluded by rule):")
            for ft, cnt in sorted(s.filtered_types.items(),
                                  key=lambda x: -x[1])[:10]:
                self.log(f"  {ft}: {cnt}")

        self.log("-" * 50)
        self.log(f"Time: {s.conversion_time:.2f}s")
        self.log(f"Output: {self.output_path}")
        self.log("")
        self.log("Prim Structure:")
        self.log("  /World")
        self.log("    /PhysicsScene")
        if self.add_ground_plane:
            self.log("    /GroundPlane")
            self.log("      /Visual   (Mesh)")
            self.log("      /Collision (Mesh + CollisionAPI)")
        if self.created_physics_materials:
            self.log("    /PhysicsMaterials")
            for pm_name in sorted(self.created_physics_materials.keys()):
                self.log(f"      /PhysMat_{pm_name}")
        self.log("    /<IFCType>")
        self.log("      /<Element>         (Xform + RigidBodyAPI*)")
        self.log("        /Visual          (Mesh + material)")
        self.log("        /Collision       (Mesh + CollisionAPI)")
        self.log("  * RigidBodyAPI only on dynamic/kinematic")
        self.log("")

        if s.converted_elements > 0:
            self.log("Isaac Sim 4.5 / Isaac Lab ready!")
            if s.physics_materials_created > 1:
                self.log(f"   {s.physics_materials_created} physics "
                         f"materials realistic friction/bounce")
            else:
                self.log("   Only 1 physics material check IFC "
                         "material data")
        self.log("=" * 70)
