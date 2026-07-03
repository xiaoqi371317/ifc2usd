"""
IFC to USD Converter v7.1 — Configuration Data
===============================================
All material databases, type maps, physics presets, and lookup tables.
"""

# ─── Visual material database (colors removed — use IFC file colors) ──
# Only neutral fallback when IFC provides no color at all.
MATERIAL_VISUAL = {
    'default': {'color': (0.7, 0.7, 0.7), 'roughness': 0.5, 'metallic': 0.0},
}

MATERIAL_ALIASES = {
    'concrete': [
        'conc', 'beton', 'cement', 'cmu',
        'precast', 'cast_in_place', 'cast-in-place',
        'reinforced', 'shotcrete', 'grout',
        'foundation', 'footing',
    ],
    'steel': [
        'stl', 'stainless', 'structural_steel',
        'mild_steel', 'galvanized', 'corten',
        'rebar', 'reinforcing',
    ],
    'iron': ['cast_iron', 'wrought_iron', 'ductile_iron'],
    'aluminum': [
        'alum', 'aluminium', 'anodized',
    ],
    'wood': [
        'oak', 'pine', 'birch', 'walnut', 'maple',
        'cherry', 'mahogany', 'teak', 'cedar', 'spruce',
        'ash', 'beech', 'poplar', 'alder', 'bamboo',
        'plywood', 'mdf', 'particle_board', 'particleboard',
        'chipboard', 'osb', 'lumber', 'hardwood', 'softwood',
        'veneer', 'parquet',
    ],
    'timber': ['glulam', 'clt', 'lvl', 'cross_laminated'],
    'glass': [
        'glz', 'glazing', 'vitrage', 'fenster',
        'tempered', 'laminated_glass', 'insulated_glass',
        'low_e', 'float_glass', 'frosted',
    ],
    'brick': [
        'brk', 'masonry', 'clinker', 'blockwork',
        'cinder_block', 'concrete_block', 'clay_brick',
    ],
    'stone': [
        'limestone', 'sandstone', 'slate', 'basalt',
        'travertine', 'quartzite', 'fieldstone',
        'flagstone', 'bluestone', 'brownstone',
    ],
    'granite': ['polished_granite'],
    'marble': ['polished_marble', 'carrara'],
    'gypsum': [
        'gyp', 'drywall', 'plasterboard', 'sheetrock',
        'wallboard', 'gypboard', 'gyproc', 'gib',
    ],
    'plaster': [
        'stucco', 'render', 'mortar', 'lime_plaster',
        'scratch_coat', 'brown_coat', 'finish_coat',
    ],
    'tile': [
        'porcelain', 'mosaic', 'terracotta', 'faience',
        'quarry_tile', 'subway_tile',
    ],
    'ceramic': ['earthenware', 'stoneware', 'vitreous'],
    'metal': ['mtl', 'alloy', 'metallic', 'sheet_metal'],
    'copper': ['bronze', 'brass', 'patina'],
    'zinc': ['galvalume', 'zinc_coated'],
    'plastic': [
        'pvc', 'upvc', 'cpvc', 'hdpe', 'ldpe', 'abs',
        'polycarbonate', 'acrylic', 'perspex', 'plexiglass',
        'nylon', 'polyester', 'polyethylene', 'polypropylene',
        'vinyl', 'laminate', 'formica', 'melamine',
        'fiberglass', 'fibreglass', 'frp', 'grp',
        'composite', 'epoxy',
    ],
    'rubber': [
        'neoprene', 'epdm', 'silicone', 'elastomer',
        'butyl', 'latex', 'vulcanized',
    ],
    'asphalt': ['bitumen', 'tar', 'roofing_felt'],
}

ELEMENT_TYPE_DEFAULT_MATERIAL = {
    'IfcWall': 'concrete',
    'IfcWallStandardCase': 'concrete',
    'IfcSlab': 'concrete',
    'IfcBeam': 'concrete',
    'IfcColumn': 'concrete',
    'IfcFooting': 'concrete',
    'IfcPile': 'concrete',
    'IfcStair': 'concrete',
    'IfcStairFlight': 'concrete',
    'IfcRamp': 'concrete',
    'IfcRampFlight': 'concrete',
    'IfcRoof': 'concrete',
    'IfcWindow': 'glass',
    'IfcCurtainWall': 'glass',
    'IfcDoor': 'wood',
    'IfcMember': 'steel',
    'IfcPlate': 'steel',
    'IfcRailing': 'metal',
    'IfcCovering': 'gypsum',
    'IfcFurnishingElement': 'wood',
    'IfcFurniture': 'wood',
    'IfcSanitaryTerminal': 'ceramic',
    'IfcFlowSegment': 'metal',
    'IfcFlowFitting': 'metal',
    'IfcFlowTerminal': 'metal',
    'IfcFlowController': 'metal',
    'IfcLightFixture': 'metal',
    'IfcElectricAppliance': 'plastic',
    'IfcCommunicationsAppliance': 'plastic',
    'IfcBuildingElementProxy': 'concrete',
    'IfcChimney': 'brick',
    'IfcShadingDevice': 'aluminum',
    'IfcDiscreteAccessory': 'steel',
    'IfcMechanicalFastener': 'steel',
    'IfcFastener': 'steel',
    'IfcTransportElement': 'steel',
}

DEFAULT_EXCLUDE = {
    'IfcOpeningElement', 'IfcAnnotation', 'IfcGrid',
    'IfcRelSpaceBoundary', 'IfcVirtualElement',
    'IfcSpace', 'IfcSpatialZone', 'IfcExternalSpatialElement',
    'IfcExternalSpatialStructureElement',
    'IfcBuildingStorey', 'IfcBuilding', 'IfcSite', 'IfcProject',
    'IfcSpatialStructureElement', 'IfcSpatialElement',
    'IfcGeographicElement',
}

SPATIAL_KEYWORDS = {
    'space', 'spatial', 'zone', 'storey', 'story',
    'building', 'site', 'project', 'external',
}

STATIC_IFC_TYPES = {
    'IfcWall', 'IfcWallStandardCase',
    'IfcSlab', 'IfcBeam', 'IfcColumn',
    'IfcStair', 'IfcStairFlight',
    'IfcRamp', 'IfcRampFlight',
    'IfcRoof', 'IfcFooting', 'IfcPile',
    'IfcPlate', 'IfcCurtainWall',
    'IfcMember', 'IfcChimney', 'IfcShadingDevice',
}

ATTACHED_IFC_TYPES = {
    'IfcFurnishingElement', 'IfcFurniture',
    'IfcDiscreteAccessory', 'IfcMechanicalFastener', 'IfcFastener',
    'IfcCovering', 'IfcRailing',
    'IfcFlowTerminal', 'IfcFlowSegment', 'IfcFlowFitting',
    'IfcFlowController', 'IfcFlowMovingDevice',
    'IfcFlowStorageDevice', 'IfcFlowTreatmentDevice',
    'IfcEnergyConversionDevice',
    'IfcDistributionElement', 'IfcDistributionFlowElement',
    'IfcDistributionControlElement',
    'IfcElectricAppliance', 'IfcElectricDistributionBoard',
    'IfcElectricMotor', 'IfcElectricGenerator',
    'IfcSanitaryTerminal', 'IfcLightFixture',
    'IfcCommunicationsAppliance', 'IfcFireSuppressionTerminal',
    'IfcBuildingElementProxy', 'IfcBuildingElementPart',
}

FREESTANDING_KEYWORDS = {
    'chair', 'table', 'desk', 'sofa', 'couch',
    'bed', 'cart', 'trolley', 'stool', 'bench',
    'movable', 'portable', 'freestanding', 'loose',
    'box', 'crate', 'barrel', 'container',
    'rug', 'mat', 'carpet_loose',
    'lamp_floor', 'floor_lamp', 'standing_lamp',
    'shelf_free', 'bookcase_free',
    'ottoman', 'armchair', 'recliner',
    'nightstand', 'end_table', 'coffee_table',
    'dining_table', 'dining_chair',
}

KINEMATIC_IFC_TYPES = {
    'IfcDoor', 'IfcWindow', 'IfcTransportElement',
}

MATERIAL_DENSITY = {
    'concrete': 2400.0, 'steel': 7850.0, 'iron': 7200.0,
    'aluminum': 2700.0, 'wood': 600.0,   'timber': 550.0,
    'glass': 2500.0,    'brick': 1900.0,  'stone': 2600.0,
    'granite': 2750.0,  'marble': 2700.0, 'ceramic': 2400.0,
    'metal': 7000.0,    'copper': 8960.0, 'zinc': 7130.0,
    'plastic': 1200.0,  'gypsum': 800.0,  'plaster': 1200.0,
    'rubber': 1100.0,   'default': 1000.0,
}

COLLISION_APPROXIMATION_MAP = {
    'IfcWall': 'convexHull', 'IfcWallStandardCase': 'convexHull',
    'IfcSlab': 'convexHull', 'IfcPlate': 'convexHull',
    'IfcCovering': 'convexHull', 'IfcRoof': 'convexHull',
    'IfcColumn': 'convexHull', 'IfcBeam': 'convexHull',
    'IfcMember': 'convexHull', 'IfcFooting': 'convexHull',
    'IfcPile': 'convexHull',
    'IfcStair': 'convexDecomposition',
    'IfcStairFlight': 'convexDecomposition',
    'IfcRamp': 'convexDecomposition',
    'IfcRampFlight': 'convexDecomposition',
    'IfcCurtainWall': 'convexDecomposition',
    'IfcRailing': 'convexDecomposition',
    'IfcDoor': 'convexDecomposition',
    'IfcWindow': 'convexDecomposition',
    'IfcFurnishingElement': 'convexDecomposition',
    'IfcFurniture': 'convexDecomposition',
    'IfcBuildingElementProxy': 'convexDecomposition',
    'IfcSanitaryTerminal': 'convexDecomposition',
    'IfcFlowTerminal': 'convexHull',
    'IfcLightFixture': 'convexHull',
}

PHYSICS_MATERIAL_PRESETS = {
    'concrete': {'static_friction': 1.2, 'dynamic_friction': 1.0, 'restitution': 0.05},
    'steel':    {'static_friction': 0.8, 'dynamic_friction': 0.6, 'restitution': 0.1},
    'wood':     {'static_friction': 1.0, 'dynamic_friction': 0.8, 'restitution': 0.05},
    'timber':   {'static_friction': 1.0, 'dynamic_friction': 0.8, 'restitution': 0.05},
    'glass':    {'static_friction': 0.6, 'dynamic_friction': 0.4, 'restitution': 0.02},
    'brick':    {'static_friction': 1.3, 'dynamic_friction': 1.1, 'restitution': 0.02},
    'stone':    {'static_friction': 1.2, 'dynamic_friction': 1.0, 'restitution': 0.05},
    'granite':  {'static_friction': 1.2, 'dynamic_friction': 1.0, 'restitution': 0.05},
    'marble':   {'static_friction': 0.8, 'dynamic_friction': 0.6, 'restitution': 0.02},
    'tile':     {'static_friction': 0.9, 'dynamic_friction': 0.7, 'restitution': 0.03},
    'ceramic':  {'static_friction': 0.9, 'dynamic_friction': 0.7, 'restitution': 0.03},
    'rubber':   {'static_friction': 2.0, 'dynamic_friction': 1.8, 'restitution': 0.3},
    'asphalt':  {'static_friction': 1.4, 'dynamic_friction': 1.2, 'restitution': 0.02},
    'metal':    {'static_friction': 0.8, 'dynamic_friction': 0.6, 'restitution': 0.1},
    'iron':     {'static_friction': 0.8, 'dynamic_friction': 0.6, 'restitution': 0.1},
    'aluminum': {'static_friction': 0.7, 'dynamic_friction': 0.5, 'restitution': 0.08},
    'copper':   {'static_friction': 0.8, 'dynamic_friction': 0.6, 'restitution': 0.1},
    'zinc':     {'static_friction': 0.75, 'dynamic_friction': 0.55, 'restitution': 0.08},
    'plastic':  {'static_friction': 0.7, 'dynamic_friction': 0.5, 'restitution': 0.15},
    'gypsum':   {'static_friction': 1.0, 'dynamic_friction': 0.8, 'restitution': 0.02},
    'plaster':  {'static_friction': 1.0, 'dynamic_friction': 0.8, 'restitution': 0.02},
    'default':  {'static_friction': 1.0, 'dynamic_friction': 0.8, 'restitution': 0.05},
}

SEMANTIC_MAP = {
    'IfcWall': 'wall', 'IfcWallStandardCase': 'wall',
    'IfcSlab': 'floor', 'IfcRoof': 'ceiling',
    'IfcDoor': 'door', 'IfcWindow': 'window',
    'IfcColumn': 'column', 'IfcBeam': 'beam',
    'IfcStair': 'staircase', 'IfcStairFlight': 'staircase',
    'IfcRamp': 'ramp', 'IfcRampFlight': 'ramp',
    'IfcRailing': 'railing',
    'IfcPlate': 'plate', 'IfcMember': 'structural_member',
    'IfcCovering': 'covering', 'IfcCurtainWall': 'curtain_wall',
    'IfcFooting': 'foundation', 'IfcPile': 'foundation',
    'IfcFurnishingElement': 'furniture', 'IfcFurniture': 'furniture',
    'IfcBuildingElementProxy': 'building_element',
    'IfcFlowTerminal': 'mep_terminal',
    'IfcFlowSegment': 'mep_pipe',
    'IfcSanitaryTerminal': 'sanitary',
    'IfcLightFixture': 'light',
    'IfcElectricAppliance': 'appliance',
    'IfcDiscreteAccessory': 'accessory',
    'IfcChimney': 'chimney',
    'IfcShadingDevice': 'shading',
    'IfcTransportElement': 'transport',
}
