"""
IFC → USD 交互式转换器 — Web 后端
===================================
动态分类：根据 IFC 类型继承树自动分组，非硬编码。
"""

import os, sys, json, uuid, re, math
from pathlib import Path
from collections import OrderedDict
from flask import (Flask, render_template, request, session,
                   send_file, jsonify)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ifc_to_usd.converter import IFCtoUSDConverter
from ifc_to_usd.ifc_index import IFCIndex, normalise_physics_type
from ifc_to_usd.config import (MATERIAL_ALIASES, MATERIAL_DENSITY,
                                PHYSICS_MATERIAL_PRESETS,
                                COLLISION_APPROXIMATION_MAP,
                                ELEMENT_TYPE_DEFAULT_MATERIAL,
                                ATTACHED_IFC_TYPES, STATIC_IFC_TYPES,
                                KINEMATIC_IFC_TYPES)

app = Flask(__name__)
app.secret_key = 'ifc-to-usd-dynamic-key'
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / 'uploads'
OUTPUT_DIR = BASE_DIR / 'output'
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
PREVIEW_CACHE = {}

HAS_IFCOPENSHELL = False
try:
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.element
    HAS_IFCOPENSHELL = True
except ImportError:
    pass

# ═══════════════════════════════════════════════════════════════════
#  IFC 类型 → 中文名（兜底字典，未覆盖的会自动生成）
# ═══════════════════════════════════════════════════════════════════
IFC_TYPE_CN = {
    'IfcWall': '墙', 'IfcWallStandardCase': '标准墙',
    'IfcSlab': '楼板', 'IfcBeam': '梁', 'IfcColumn': '柱',
    'IfcPlate': '钢板/平板', 'IfcMember': '杆件', 'IfcFooting': '基础',
    'IfcPile': '桩', 'IfcStair': '楼梯', 'IfcStairFlight': '梯段',
    'IfcRamp': '坡道', 'IfcRampFlight': '坡道段', 'IfcRoof': '屋顶',
    'IfcCurtainWall': '幕墙', 'IfcWindow': '窗', 'IfcDoor': '门',
    'IfcRailing': '栏杆', 'IfcCovering': '覆盖层',
    'IfcFurnishingElement': '家具构件', 'IfcFurniture': '家具',
    'IfcShadingDevice': '遮阳设备', 'IfcChimney': '烟囱',
    'IfcBuildingElementProxy': '建筑构件代理',
    'IfcDiscreteAccessory': '连接件', 'IfcMechanicalFastener': '机械紧固件',
    'IfcFastener': '紧固件', 'IfcTransportElement': '运输设备',
    'IfcFlowTerminal': '流体末端', 'IfcFlowSegment': '流体管段',
    'IfcFlowFitting': '流体接头', 'IfcFlowController': '流体控制器',
    'IfcFlowMovingDevice': '流体动力设备', 'IfcFlowStorageDevice': '流体存储设备',
    'IfcFlowTreatmentDevice': '流体处理设备',
    'IfcEnergyConversionDevice': '能量转换设备',
    'IfcElectricAppliance': '电器设备',
    'IfcElectricDistributionBoard': '配电箱',
    'IfcCommunicationAppliance': '通讯设备',
    'IfcSanitaryTerminal': '卫生器具', 'IfcLightFixture': '灯具',
    'IfcFireSuppressionTerminal': '消防末端',
    'IfcDistributionFlowElement': '分配流体元素',
    'IfcDistributionControlElement': '分配控制元素',
    'IfcBuildingElementPart': '建筑构件部分',
    'IfcBuildingElement': '建筑元素', 'IfcGeographicElement': '地理元素',
    'IfcElementAssembly': '构件装配', 'IfcSurfaceFeature': '表面特征',
    'IfcAnnotation': '注释', 'IfcOpeningElement': '开洞',
    'IfcReinforcingBar': '钢筋', 'IfcReinforcingMesh': '钢筋网',
    'IfcTendon': '预应力筋', 'IfcTendonAnchor': '锚具',
    'IfcVibrationDamper': '减振器', 'IfcVibrationIsolator': '隔振器',
}

# ═══════════════════════════════════════════════════════════════════
#  抽象父类型 → 类别名（用于动态分组）
# ═══════════════════════════════════════════════════════════════════
CATEGORY_PARENTS = {
    'IfcBuildingElement', 'IfcFurnishingElement', 'IfcDistributionElement',
    'IfcTransportElement', 'IfcFeatureElement', 'IfcReinforcingElement',
    'IfcGeographicElement', 'IfcElementAssembly',
}

CATEGORY_INFO = {
    'IfcBuildingElement':     {'name': '建筑结构', 'icon': '🏗️'},
    'IfcFurnishingElement':   {'name': '家具设备', 'icon': '🛋️'},
    'IfcDistributionElement': {'name': '机电管线', 'icon': '⚡'},
    'IfcTransportElement':    {'name': '运输设备', 'icon': '🚚'},
    'IfcFeatureElement':      {'name': '特征元素', 'icon': '🔲'},
    'IfcReinforcingElement':  {'name': '钢筋',     'icon': '🔩'},
    'IfcGeographicElement':   {'name': '地理元素', 'icon': '🌍'},
    'IfcElementAssembly':     {'name': '装配组件', 'icon': '🧩'},
}

# ── 材质/物理/碰撞 中文映射 ──────────────────────────────────────
MATERIAL_CN = {
    'concrete': '混凝土', 'steel': '钢材', 'iron': '铸铁',
    'aluminum': '铝材', 'wood': '木材', 'timber': '木结构',
    'glass': '玻璃', 'brick': '砖', 'stone': '石材',
    'granite': '花岗岩', 'marble': '大理石', 'tile': '瓷砖',
    'ceramic': '陶瓷', 'metal': '金属', 'copper': '铜',
    'zinc': '锌', 'plastic': '塑料', 'gypsum': '石膏',
    'plaster': '抹灰', 'asphalt': '沥青', 'rubber': '橡胶',
    'default': '默认',
}

PHYSICS_CN = {
    'static': '静态', 'dynamic_free': '动态', 'kinematic': '运动学',
    'attached': '附着', 'none': '无',
}

COLLISION_CN = {
    'convexDecomposition': '凸分解', 'convexHull': '凸包',
    'meshSimplification': '网格简化', 'boundingSphere': '包围球',
    'boundingCube': '包围盒', 'none': '无',
}


# ═══════════════════════════════════════════════════════════════════
#  动态分类核心
# ═══════════════════════════════════════════════════════════════════

def auto_cn_name(ifc_type: str) -> str:
    """从 IFC 类型名自动生成中文名."""
    if ifc_type in IFC_TYPE_CN:
        return IFC_TYPE_CN[ifc_type]
    name = ifc_type.replace('Ifc', '')
    name = re.sub(r'([a-z])([A-Z])', r'\1 \2', name)
    name = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', name)
    return name


def get_category_parent(ifc_type: str, schema) -> str:
    """沿 IFC 继承树向上查找，返回属于 CATEGORY_PARENTS 的父类型名."""
    # 自身就是分类父类型（如 IfcElementAssembly）
    if ifc_type in CATEGORY_PARENTS:
        return ifc_type
    try:
        decl = schema.declaration_by_name(ifc_type)
        current = decl.supertype()
        while current:
            name = current.name()
            if name in CATEGORY_PARENTS:
                return name
            current = current.supertype()
    except Exception:
        pass
    return None


def get_category_info(cat_parent: str) -> dict:
    """获取类别显示信息."""
    if cat_parent and cat_parent in CATEGORY_INFO:
        return dict(CATEGORY_INFO[cat_parent])
    return {'name': '其他', 'icon': '📦'}


# ═══════════════════════════════════════════════════════════════════
#  解析 IFC
# ═══════════════════════════════════════════════════════════════════

def get_ifc_element_types(ifc_path: str) -> dict:
    """解析 IFC 文件，按动态类别分组返回元素详细信息."""
    if not HAS_IFCOPENSHELL:
        return {'error': 'ifcopenshell 未安装'}

    try:
        ifc_file = ifcopenshell.open(ifc_path)
    except Exception as e:
        return {'error': f'无法打开 IFC 文件: {e}'}

    try:
        profile = IFCIndex(
            ifc_file,
            material_aliases=MATERIAL_ALIASES,
            fallback_type_material=ELEMENT_TYPE_DEFAULT_MATERIAL,
            density_by_material=MATERIAL_DENSITY,
            physics_presets=PHYSICS_MATERIAL_PRESETS,
            collision_map=COLLISION_APPROXIMATION_MAP,
        ).build().profile()
        return {
            'categories': profile.get('categories', []),
            'schema': profile.get('schema', ''),
            'unit_scale': profile.get('unit_scale', 1.0),
            'total_types': profile.get('total_types', 0),
            'total_elements': profile.get('total_elements', 0),
        }
    except Exception:
        pass

    # 获取 schema 用于继承树分析
    try:
        import ifcopenshell.ifcopenshell_wrapper as wrapper
        schema = wrapper.schema_by_name(ifc_file.schema_identifier)
    except Exception:
        schema = None

    from ifc_to_usd.config import DEFAULT_EXCLUDE, SPATIAL_KEYWORDS

    # ── 构建 IfcSurfaceStyle 颜色映射 ────────────────────────────
    color_map = {}
    try:
        for ss in ifc_file.by_type('IfcSurfaceStyle'):
            name = getattr(ss, 'Name', None)
            if not name:
                continue
            name = str(name).strip().lower()
            for style_item in (getattr(ss, 'Styles', []) or []):
                if style_item is None:
                    continue
                st = style_item.is_a() if hasattr(style_item, 'is_a') else ''
                if st not in ('IfcSurfaceStyleRendering', 'IfcSurfaceStyleShading'):
                    continue
                color = getattr(style_item, 'SurfaceColour', None)
                if color is None:
                    continue
                try:
                    r = float(color.Red() if callable(color.Red) else color.Red)
                    g = float(color.Green() if callable(color.Green) else color.Green)
                    b = float(color.Blue() if callable(color.Blue) else color.Blue)
                    color_map[name] = (r, g, b)
                except Exception:
                    pass
    except Exception:
        pass

    # ── 过滤 ────────────────────────────────────────────────────
    def should_include(elem_type):
        if not elem_type:
            return False
        if elem_type in DEFAULT_EXCLUDE:
            return False
        lower = elem_type.lower().replace('ifc', '')
        for kw in SPATIAL_KEYWORDS:
            if kw in lower:
                if kw == 'space' and 'spacer' in lower:
                    continue
                return False
        return True

    def is_spatial_element(elem):
        for base in ['IfcSpace', 'IfcSpatialElement',
                     'IfcSpatialStructureElement', 'IfcSpatialZone',
                     'IfcExternalSpatialElement', 'IfcVirtualElement']:
            try:
                if elem.is_a(base):
                    return True
            except Exception:
                pass
        return False

    def get_element_storey(elem):
        try:
            contained = getattr(elem, 'ContainedInStructure', None) or []
            for rel in contained:
                structure = getattr(rel, 'RelatingStructure', None)
                if structure and hasattr(structure, 'is_a') and structure.is_a('IfcBuildingStorey'):
                    return str(getattr(structure, 'Name', '') or '')
        except Exception:
            pass
        return None

    # ── 遍历所有 IfcProduct ─────────────────────────────────────
    type_groups = {}
    try:
        products = ifc_file.by_type('IfcProduct')
    except Exception:
        products = []

    for elem in products:
        et = elem.is_a() if hasattr(elem, 'is_a') else ''
        if not should_include(et) or is_spatial_element(elem):
            continue

        eid = getattr(elem, 'id', None)
        if callable(eid):
            eid = eid()
        ename = getattr(elem, 'Name', '') or ''
        gid = getattr(elem, 'GlobalId', None)
        if callable(gid):
            gid = gid()

        storey = get_element_storey(elem)

        mat_name = ''
        ifc_color = None
        try:
            assocs = getattr(elem, 'HasAssociations', []) or []
            for assoc in assocs:
                if assoc and assoc.is_a('IfcRelAssociatesMaterial'):
                    rm = getattr(assoc, 'RelatingMaterial', None)
                    if rm and rm.is_a('IfcMaterial'):
                        mat_name = str(getattr(rm, 'Name', '') or '')
                        ifc_color = color_map.get(mat_name.strip().lower())
                        break
        except Exception:
            pass

        if et not in type_groups:
            # 动态确定所属类别
            cat_parent = get_category_parent(et, schema) if schema else None
            cat_info = get_category_info(cat_parent)
            type_groups[et] = {
                'type': et,
                'cn_name': auto_cn_name(et),
                'category': cat_info,
                'count': 0,
                'elements': [],
                'sample_material': mat_name,
                'sample_color': ifc_color,
                'storeys': set(),
            }
        g = type_groups[et]
        g['count'] += 1
        if mat_name:
            g['sample_material'] = mat_name
        if ifc_color:
            g['sample_color'] = ifc_color
        if storey:
            g['storeys'].add(storey)

        el_info = {
            'id': eid,
            'name': ename or '(未命名)',
            'global_id': str(gid) if gid else '',
            'storey': storey or '',
            'material': mat_name,
            'color': list(ifc_color) if ifc_color else None,
        }
        g['elements'].append(el_info)

    # ── 按类别分组 ──────────────────────────────────────────────
    categories_map = OrderedDict()
    for ifc_type, g in type_groups.items():
        cat_name = g['category']['name']
        if cat_name not in categories_map:
            categories_map[cat_name] = {
                'name': cat_name,
                'icon': g['category']['icon'],
                'types': [],
            }
        categories_map[cat_name]['types'].append(_build_type_config(g))

    # 按元素总数降序排列
    result = sorted(categories_map.values(),
                    key=lambda c: -sum(t['count'] for t in c['types']))
    return {'categories': result}


def _build_type_config(g):
    """为单个 IFC 类型构建完整配置."""
    et = g['type']
    default_mat = ELEMENT_TYPE_DEFAULT_MATERIAL.get(et, 'default')
    default_density = MATERIAL_DENSITY.get(default_mat, 1000.0)
    default_physics = 'static'
    if et in KINEMATIC_IFC_TYPES:
        default_physics = 'kinematic'
    elif et in ATTACHED_IFC_TYPES:
        default_physics = 'attached'
    default_collision = COLLISION_APPROXIMATION_MAP.get(et, 'convexDecomposition')
    preset = PHYSICS_MATERIAL_PRESETS.get(default_mat, PHYSICS_MATERIAL_PRESETS['default'])

    return {
        'type': et,
        'cn_name': g.get('cn_name', et.replace('Ifc', '')),
        'count': g['count'],
        'elements': g['elements'][:20],
        'sample_material': g.get('sample_material', ''),
        'sample_color': g.get('sample_color'),
        'storeys': sorted(g.get('storeys', [])),
        'defaults': {
            'material_type': default_mat,
            'density': default_density,
            'physics_type': default_physics,
            'static_friction': preset['static_friction'],
            'dynamic_friction': preset['dynamic_friction'],
            'restitution': preset['restitution'],
            'collision_approximation': default_collision,
        }
    }


# ═══════════════════════════════════════════════════════════════════
#  可视化预览数据
# ═══════════════════════════════════════════════════════════════════

def _set_geom_setting(settings, key, value):
    try:
        settings.set(key, value)
    except Exception:
        pass


def _preview_geom_settings():
    settings = ifcopenshell.geom.settings()
    _set_geom_setting(settings, 'use-world-coords', True)
    _set_geom_setting(settings, 'weld-vertices', True)
    _set_geom_setting(settings, 'apply-default-materials', True)
    return settings


def _finite_triplet(values):
    if not values or len(values) != 3:
        return None
    try:
        out = [float(v) for v in values]
    except Exception:
        return None
    return out if all(math.isfinite(v) for v in out) else None


def _bbox_from_geometry(geometry):
    verts = getattr(geometry, 'verts', None)
    if not verts or len(verts) < 3:
        return None
    xs = [float(v) for v in verts[0::3]]
    ys = [float(v) for v in verts[1::3]]
    zs = [float(v) for v in verts[2::3]]
    if not xs or not ys or not zs:
        return None
    mn = [min(xs), min(ys), min(zs)]
    mx = [max(xs), max(ys), max(zs)]
    if not _finite_triplet(mn) or not _finite_triplet(mx):
        return None
    return {
        'min': mn,
        'max': mx,
        'center': [(mn[i] + mx[i]) * 0.5 for i in range(3)],
        'size': [max(mx[i] - mn[i], 0.0) for i in range(3)],
    }


def _mesh_from_geometry(geometry, max_triangles):
    verts = getattr(geometry, 'verts', None)
    faces = getattr(geometry, 'faces', None)
    if not verts or not faces or len(verts) < 9 or len(faces) < 3:
        return None
    tri_count = len(faces) // 3
    vertex_count = len(verts) // 3
    if tri_count <= 0 or tri_count > max_triangles or vertex_count <= 0:
        return None

    positions = []
    try:
        for i in range(0, vertex_count * 3, 3):
            x = float(verts[i])
            y = float(verts[i + 1])
            z = float(verts[i + 2])
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                return None
            positions.extend([round(x, 4), round(z, 4), round(-y, 4)])

        indices = []
        for i in range(0, tri_count * 3):
            idx = int(faces[i])
            if idx < 0 or idx >= vertex_count:
                return None
            indices.append(idx)
    except Exception:
        return None

    return {
        'positions': positions,
        'indices': indices,
        'vertices': vertex_count,
        'triangles': tri_count,
    }


def _round_vec(values):
    return [round(float(v), 4) for v in values]


def _sample_preview_elements(index: IFCIndex, products, max_elements, max_per_type):
    buckets = OrderedDict()
    for elem in products:
        if not index.should_process(elem):
            continue
        et = elem.is_a() if hasattr(elem, 'is_a') else ''
        if not et:
            continue
        bucket = buckets.setdefault(et, [])
        if len(bucket) < max_per_type:
            bucket.append(elem)

    cursors = {et: 0 for et in buckets}
    selected = []
    while len(selected) < max_elements:
        added = False
        for et, elems in buckets.items():
            idx = cursors[et]
            if idx >= len(elems):
                continue
            selected.append(elems[idx])
            cursors[et] += 1
            added = True
            if len(selected) >= max_elements:
                break
        if not added:
            break
    return selected


def build_ifc_visual_preview(
    ifc_path: str,
    max_elements=1600,
    max_per_type=180,
    include_mesh=False,
    max_mesh_triangles=160000,
    max_element_triangles=6000,
):
    if not HAS_IFCOPENSHELL:
        return {'error': 'ifcopenshell 未安装'}
    try:
        ifc_file = ifcopenshell.open(ifc_path)
    except Exception as e:
        return {'error': f'无法打开 IFC 文件: {e}'}

    index = IFCIndex(
        ifc_file,
        material_aliases=MATERIAL_ALIASES,
        fallback_type_material=ELEMENT_TYPE_DEFAULT_MATERIAL,
        density_by_material=MATERIAL_DENSITY,
        physics_presets=PHYSICS_MATERIAL_PRESETS,
        collision_map=COLLISION_APPROXIMATION_MAP,
    ).build()
    settings = _preview_geom_settings()

    try:
        products = ifc_file.by_type('IfcProduct')
    except Exception:
        products = []
    candidates = _sample_preview_elements(index, products, max_elements, max_per_type)

    elements = []
    type_stats = OrderedDict()
    category_stats = OrderedDict()
    bounds_min = [float('inf'), float('inf'), float('inf')]
    bounds_max = [float('-inf'), float('-inf'), float('-inf')]
    attempted = 0
    skipped = 0
    mesh_elements = 0
    mesh_triangles = 0

    for elem in candidates:
        attempted += 1
        try:
            shape = ifcopenshell.geom.create_shape(settings, elem)
            geometry = shape.geometry if shape and hasattr(shape, 'geometry') else None
            bbox = _bbox_from_geometry(geometry)
            if not bbox:
                skipped += 1
                continue
        except Exception:
            skipped += 1
            continue

        et = elem.is_a() if hasattr(elem, 'is_a') else 'Unknown'
        category = index.category_for(elem)
        mats = index.material_infos_for_element(elem, geometry=geometry)
        color = list(mats[0].diffuse_color) if mats else [0.7, 0.7, 0.7]
        material_name = mats[0].name if mats else ''
        storey = index.get_storey_name(elem) or ''
        eid = elem.id() if callable(getattr(elem, 'id', None)) else getattr(elem, 'id', 0)
        gid = getattr(elem, 'GlobalId', '') or ''
        mesh = None
        if include_mesh and mesh_triangles < max_mesh_triangles:
            remaining = max_mesh_triangles - mesh_triangles
            mesh = _mesh_from_geometry(
                geometry,
                max_triangles=min(max_element_triangles, remaining),
            )
            if mesh:
                mesh_elements += 1
                mesh_triangles += mesh['triangles']

        for i in range(3):
            bounds_min[i] = min(bounds_min[i], bbox['min'][i])
            bounds_max[i] = max(bounds_max[i], bbox['max'][i])

        element_info = {
            'id': int(eid or 0),
            'global_id': str(gid() if callable(gid) else gid or ''),
            'type': et,
            'name': str(getattr(elem, 'Name', '') or ''),
            'storey': storey,
            'category': category.get('name', '其他'),
            'category_key': category.get('key', 'Other'),
            'material': material_name,
            'color': [round(float(c), 4) for c in color],
            'min': _round_vec(bbox['min']),
            'max': _round_vec(bbox['max']),
            'center': _round_vec(bbox['center']),
            'size': _round_vec(bbox['size']),
        }
        if mesh:
            element_info['mesh'] = mesh
        elements.append(element_info)

        ts = type_stats.setdefault(et, {
            'type': et,
            'count': 0,
            'category': category.get('name', '其他'),
            'color': [round(float(c), 4) for c in color],
        })
        ts['count'] += 1

        ck = category.get('key', 'Other')
        cs = category_stats.setdefault(ck, {
            'key': ck,
            'name': category.get('name', '其他'),
            'count': 0,
        })
        cs['count'] += 1

    if not elements:
        return {
            'elements': [],
            'types': [],
            'categories': [],
            'bounds': None,
            'stats': {
                'attempted': attempted,
                'returned': 0,
                'skipped': skipped,
                'mesh_elements': 0,
                'mesh_triangles': 0,
            },
        }

    return {
        'schema': index.schema_name,
        'unit_scale': index.unit_scale,
        'elements': elements,
        'types': sorted(type_stats.values(), key=lambda x: -x['count']),
        'categories': sorted(category_stats.values(), key=lambda x: -x['count']),
        'bounds': {
            'min': _round_vec(bounds_min),
            'max': _round_vec(bounds_max),
            'size': _round_vec([bounds_max[i] - bounds_min[i] for i in range(3)]),
        },
        'stats': {
            'attempted': attempted,
            'returned': len(elements),
            'skipped': skipped,
            'max_elements': max_elements,
            'max_per_type': max_per_type,
            'mesh_elements': mesh_elements,
            'mesh_triangles': mesh_triangles,
        },
    }


# ═══════════════════════════════════════════════════════════════════
#  Flask Routes
# ═══════════════════════════════════════════════════════════════════

@app.route('/')
def index():
    return render_template('index.html',
                           material_type_options=MATERIAL_CN,
                           physics_type_options=PHYSICS_CN,
                           collision_options=COLLISION_CN,
                           ifc_type_cn=IFC_TYPE_CN)


@app.route('/upload', methods=['POST'])
def upload():
    if 'ifc_file' not in request.files:
        return jsonify({'error': '请选择 IFC 文件'}), 400
    f = request.files['ifc_file']
    if f.filename == '':
        return jsonify({'error': '未选择文件'}), 400
    if not f.filename.lower().endswith('.ifc'):
        return jsonify({'error': '文件格式必须为 .ifc'}), 400

    uid = __import__('uuid').uuid4().hex[:12]
    safe_name = f"{uid}_{f.filename}"
    save_path = UPLOAD_DIR / safe_name
    f.save(str(save_path))

    if not HAS_IFCOPENSHELL:
        return jsonify({'error': 'ifcopenshell 未安装，请先 pip install ifcopenshell'}), 500

    result = get_ifc_element_types(str(save_path))
    if 'error' in result:
        return jsonify({'error': result['error']}), 400

    categories = result.get('categories', [])
    if not categories:
        return jsonify({'error': '未找到可转换的元素'}), 400

    session['ifc_filename'] = safe_name
    session['original_filename'] = f.filename

    return jsonify({
        'success': True,
        'filename': safe_name,
        'original_name': f.filename,
        'categories': categories,
        'total_types': sum(len(c['types']) for c in categories),
        'total_elements': sum(sum(t['count'] for t in c['types']) for c in categories),
    })


@app.route('/preview')
def preview():
    ifc_name = session.get('ifc_filename')
    if not ifc_name:
        return jsonify({'error': '请先上传 IFC 文件'}), 400
    save_path = UPLOAD_DIR / ifc_name
    if not save_path.exists():
        return jsonify({'error': '上传文件已丢失，请重新上传'}), 400

    try:
        max_elements = int(request.args.get('max', 1600))
    except Exception:
        max_elements = 1600
    max_elements = max(200, min(3000, max_elements))
    max_per_type = max(20, min(300, int(max_elements / 8)))
    include_mesh = str(request.args.get('mesh', '')).lower() in ('1', 'true', 'yes')

    cache_key = (ifc_name, save_path.stat().st_mtime_ns, max_elements, include_mesh)
    cached = PREVIEW_CACHE.get(cache_key)
    if cached:
        return jsonify(cached)

    result = build_ifc_visual_preview(
        str(save_path),
        max_elements=max_elements,
        max_per_type=max_per_type,
        include_mesh=include_mesh,
    )
    if 'error' in result:
        return jsonify({'error': result['error']}), 400

    PREVIEW_CACHE.clear()
    PREVIEW_CACHE[cache_key] = result
    return jsonify(result)


@app.route('/convert', methods=['POST'])
def convert():
    ifc_name = session.get('ifc_filename')
    if not ifc_name:
        return jsonify({'error': '请先上传 IFC 文件'}), 400

    save_path = UPLOAD_DIR / ifc_name
    if not save_path.exists():
        return jsonify({'error': '上传文件已丢失，请重新上传'}), 400

    data = request.get_json()
    if not data or 'config' not in data:
        return jsonify({'error': '未提供配置'}), 400

    user_config = data['config']
    user_overrides = {}
    for type_name, cfg in user_config.items():
        over = {}
        for key in ('material_type', 'physics_type', 'collision_approximation'):
            if cfg.get(key):
                over[key] = (normalise_physics_type(cfg[key])
                             if key == 'physics_type' else cfg[key])
        for key in ('density', 'static_friction', 'dynamic_friction', 'restitution'):
            if cfg.get(key) is not None:
                try:
                    over[key] = float(cfg[key])
                except Exception:
                    pass
        if over:
            user_overrides[type_name] = over

    out_name = f"{Path(ifc_name).stem}_转换结果.usd"
    out_path = OUTPUT_DIR / out_name

    converter_config = {
        'verbose': False, 'add_materials': True, 'up_axis': 'Z',
        'add_physics': True, 'physics_mode': 'mixed',
        'collision_approximation': 'convexDecomposition',
        'add_ground_plane': True, 'add_semantic_labels': True,
        'add_collision_groups': False,
    }

    try:
        converter = IFCtoUSDConverter(
            str(save_path), str(out_path),
            converter_config, user_overrides=user_overrides,
        )
        stats = converter.convert()
        if stats.converted_elements == 0:
            return jsonify({'error': '转换失败：没有元素被成功转换'}), 400
    except Exception as e:
        return jsonify({'error': f'转换出错: {str(e)}'}), 500

    try:
        save_path.unlink()
    except Exception:
        pass

    return jsonify({
        'success': True,
        'output': out_name,
        'stats': {
            'total': stats.total_elements,
            'converted': stats.converted_elements,
            'skipped': stats.skipped_elements,
            'failed': stats.failed_elements,
            'materials': stats.materials_created,
            'physics_materials': stats.physics_materials_created,
            'static': stats.static_colliders,
            'dynamic': stats.dynamic_bodies,
            'kinematic': stats.kinematic_bodies,
            'time': round(stats.conversion_time, 2),
        }
    })


@app.route('/download/<filename>')
def download(filename):
    fp = OUTPUT_DIR / filename
    if not fp.exists():
        return jsonify({'error': '文件未找到'}), 404
    return send_file(str(fp), as_attachment=True)


@app.route('/cleanup', methods=['POST'])
def cleanup():
    for f in OUTPUT_DIR.glob('*_转换结果.usd'):
        try:
            f.unlink()
        except Exception:
            pass
    return jsonify({'success': True})


if __name__ == '__main__':
    debug = os.environ.get('FLASK_DEBUG') == '1'
    app.run(host='0.0.0.0', port=5000, debug=debug, use_reloader=debug)
