"""
IFC to USD Converter v7.1 — CLI Entry Point
============================================
"""

import os
import sys
import argparse
import json

from .converter import IFCtoUSDConverter
from .ifc_index import IFCIndex
from . import config as default_config


def main():
    parser = argparse.ArgumentParser(
        description='IFC → USD Converter v7.1')
    parser.add_argument('ifc_file', help='Input .ifc file')
    parser.add_argument('-o', '--output', help='Output .usd/.usda/.usdc')
    parser.add_argument('--no-physics', action='store_true')
    parser.add_argument('--physics-mode',
                        choices=['mixed', 'all_static', 'all_dynamic'],
                        default='mixed')
    parser.add_argument('--collision',
                        choices=['convexDecomposition', 'convexHull',
                                 'meshSimplification', 'none',
                                 'boundingSphere', 'boundingCube'],
                        default='convexDecomposition')
    parser.add_argument('--no-ground', action='store_true')
    parser.add_argument('--no-materials', action='store_true')
    parser.add_argument('--no-semantics', action='store_true')
    parser.add_argument('--collision-groups', action='store_true')
    parser.add_argument('--up-axis', choices=['Y', 'Z'], default='Z')
    parser.add_argument('--config',
                        help='JSON policy file with converter config and/or user_overrides')
    parser.add_argument('--dump-ifc-profile',
                        help='Write discovered IFC schema/types/material profile to JSON')
    parser.add_argument('-q', '--quiet', action='store_true')
    args = parser.parse_args()

    if not os.path.exists(args.ifc_file):
        print(f"Error: {args.ifc_file} not found")
        sys.exit(1)

    config = {
        'verbose': not args.quiet,
        'add_materials': not args.no_materials,
        'up_axis': args.up_axis,
        'add_physics': not args.no_physics,
        'physics_mode': args.physics_mode,
        'collision_approximation': args.collision,
        'add_ground_plane': not args.no_ground,
        'add_semantic_labels': not args.no_semantics,
        'add_collision_groups': args.collision_groups,
    }

    user_overrides = None
    if args.config:
        try:
            with open(args.config, 'r', encoding='utf-8-sig') as fp:
                policy = json.load(fp)
            if isinstance(policy.get('config'), dict):
                config.update(policy['config'])
            else:
                config.update({
                    k: v for k, v in policy.items()
                    if k not in ('user_overrides', 'overrides')
                })
            user_overrides = policy.get('user_overrides') or policy.get('overrides')
        except Exception as e:
            print(f"Error: failed to load config JSON: {e}")
            sys.exit(1)

    if args.dump_ifc_profile:
        try:
            import ifcopenshell

            ifc_file = ifcopenshell.open(args.ifc_file)
            index = IFCIndex(
                ifc_file,
                config=config,
                material_aliases=default_config.MATERIAL_ALIASES,
                fallback_type_material=default_config.ELEMENT_TYPE_DEFAULT_MATERIAL,
                density_by_material=default_config.MATERIAL_DENSITY,
                physics_presets=default_config.PHYSICS_MATERIAL_PRESETS,
                collision_map=default_config.COLLISION_APPROXIMATION_MAP,
            ).build()
            with open(args.dump_ifc_profile, 'w', encoding='utf-8') as fp:
                json.dump(index.profile(), fp, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"Error: failed to dump IFC profile: {e}")
            sys.exit(1)

    converter = IFCtoUSDConverter(
        args.ifc_file, args.output, config, user_overrides=user_overrides)
    stats = converter.convert()
    sys.exit(0 if stats.converted_elements > 0 else 1)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        samples = [
            "PCERT_PRA-bSI-L-Infra-3E-CES.ifc",
            "PCERT_PRA-bSI-L-Infra-3E-ARL.ifc",
        ]
        sample = next((f for f in samples if os.path.exists(f)), None)
        if sample:
            converter = IFCtoUSDConverter(sample, "building_physics.usd", {
                'add_physics': True,
                'physics_mode': 'mixed',
                'collision_approximation': 'convexDecomposition',
                'add_ground_plane': True,
                'add_semantic_labels': True,
                'add_collision_groups': False,
            })
            converter.convert()
        else:
            print("Usage: python -m ifc_to_usd <file.ifc> [options]")
            print("")
            print("v7.1 Fixes:")
            print("  - Improved material detection (60+ aliases)")
            print("  - Accurate physics type per element in summary")
            print("  - Detailed skip reasons")
    else:
        main()
