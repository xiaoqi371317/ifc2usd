"""
IFC → USD 交互式转换器 — Web 后端
===================================
动态分类：根据 IFC 类型继承树自动分组，非硬编码。
"""

import os, sys, json, uuid, re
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

HAS_IFCOPENSHELL = False
try:
    import ifcopenshell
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
    app.run(host='0.0.0.0', port=5000, debug=True)
