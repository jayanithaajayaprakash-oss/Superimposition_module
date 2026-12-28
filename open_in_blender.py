"""Blender import script for viewing Module 2 GLB results with accurate colours and depth.

Purpose:
    Imports a generated GLB (`output/superimposition_visual.glb` by default),
    configures Standard colour management (preventing Filmic/AgX desaturation),
    organises each glTF group into its own Blender Collection for one-click
    layer toggling, enforces opaque matte materials, tunes viewport clipping
    to eliminate depth flickering (z-fighting), frames the camera on the
    flyover midpoint, and optionally saves a `.blend` file.

Usage:
    Inside Blender : Scripting tab > Open > open_in_blender.py > Run Script
    Command line   : blender --python open_in_blender.py -- output/superimposition_visual.glb [save.blend]
"""
import os
import sys

import bpy
from mathutils import Euler

# Parse optional CLI arguments passed after "--" (GLB path, optional output .blend path)
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
glb = os.path.abspath(argv[0] if argv else os.path.join(here, "output", "superimposition_visual.glb"))

# Start from an empty Blender scene and import the GLB
bpy.ops.wm.read_homefile(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
scene = bpy.context.scene
# Use Standard view transform so status colours match exact sRGB hex values (AgX/Filmic wash them out)
scene.view_settings.view_transform = "Standard"

# Promote each glTF parent group EMPTY into its own Collection so layers toggle cleanly in Outliner
parents = [
    o for o in scene.collection.all_objects
    if o.type == "EMPTY" and any(c.type == "MESH" for c in o.children)
]
for parent in parents:
    coll = bpy.data.collections.new(parent.name)
    scene.collection.children.link(coll)
    for obj in list(parent.children):
        matrix = obj.matrix_world.copy()  # Preserve world transform when clearing parent
        obj.parent = None
        obj.matrix_world = matrix
        for c in list(obj.users_collection):
            c.objects.unlink(obj)
        coll.objects.link(obj)
    bpy.data.objects.remove(parent)

# Clean up any leftover empty placeholder objects from glTF import
for obj in [o for o in scene.collection.all_objects if o.type == "EMPTY" and not o.children]:
    bpy.data.objects.remove(obj)

# Configure materials to display identically in Solid shading mode (opaque, matte)
for mat in bpy.data.materials:
    node = mat.node_tree.nodes.get("Principled BSDF")
    colour = tuple(node.inputs["Base Color"].default_value)
    mat.diffuse_color = colour
    mat.roughness = 0.9
    mat.blend_method = "OPAQUE"

# Compute overall bounding-box centre to aim every 3D viewport at the flyover
meshes = [o for o in scene.collection.all_objects if o.type == "MESH"]
corners = [o.matrix_world @ v.co for o in meshes for v in o.data.vertices]
centre = [(min(c[i] for c in corners) + max(c[i] for c in corners)) / 2 for i in range(3)]

# Configure every 3D viewport for clean inspection of large-scale civil geometry
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type != "VIEW_3D":
            continue
        space = area.spaces.active
        # Raising clip_start to 1 m improves depth-buffer precision and eliminates flickering
        space.clip_start, space.clip_end = 1.0, 3000.0
        space.shading.type = "SOLID"
        space.shading.color_type = "MATERIAL"
        space.shading.light = "STUDIO"
        space.overlay.show_floor = False
        view = space.region_3d
        view.view_location = centre
        view.view_distance = 420.0
        view.view_rotation = Euler((1.15, 0.0, 1.05)).to_quaternion()

# Optionally write out a pre-configured .blend file when a second CLI argument is given
if len(argv) > 1:
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(argv[1]))
