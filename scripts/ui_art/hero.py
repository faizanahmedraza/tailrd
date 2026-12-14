"""Render the Home picture: a fan of real CV pages and a cover letter, as Tailrd makes them.

Usage: blender -b --factory-startup -P scripts/ui_art/hero.py -- <dir with sheets> <out.png> [--draft]
The sheets come from `sheets.py`. 1 unit is 10 cm; the pages lie on a plain table at z = 0.
"""

import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

WIDTH, HEIGHT = 2.1, 2.97
TABLE = "#1A5040"


def srgb(hex_color: str) -> tuple[float, float, float, float]:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return (lin[0], lin[1], lin[2], 1.0)


def paper(image: Path) -> bpy.types.Material:
    mat = bpy.data.materials.new(image.stem)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    shader = nodes["Principled BSDF"]
    shader.inputs["Roughness"].default_value = 0.75
    shader.inputs["Specular IOR Level"].default_value = 0.2
    print_ = nodes.new("ShaderNodeTexImage")
    print_.image = bpy.data.images.load(str(image))
    print_.interpolation = "Cubic"
    ink = nodes.new("ShaderNodeGamma")  # small grey print would wash out at this distance
    ink.inputs["Gamma"].default_value = 1.7
    links.new(print_.outputs["Color"], ink.inputs["Color"])
    links.new(ink.outputs["Color"], shader.inputs["Base Color"])
    links.new(ink.outputs["Color"], shader.inputs["Emission Color"])
    shader.inputs["Emission Strength"].default_value = 0.1  # paper lets some light through
    return mat


def sheet(image: Path, where: tuple[float, float, float], turn: float, curl: float) -> None:
    """One A4 page: flat, with its lower right corner lifting a little off the pile."""
    nx, ny = 56, 80
    verts, uvs = [], []
    for j in range(ny + 1):
        for i in range(nx + 1):
            u, v = i / nx, j / ny
            reach = max(0.0, u * 0.75 + (1 - v) * 0.75 - 0.78)
            lift = curl * reach**2 * 2.4
            verts.append((WIDTH * (u - 0.5) - lift * 0.3, HEIGHT * (v - 0.5) + lift * 0.25, lift))
            uvs.append((u, v))
    faces = [
        (j * (nx + 1) + i, j * (nx + 1) + i + 1, (j + 1) * (nx + 1) + i + 1, (j + 1) * (nx + 1) + i)
        for j in range(ny)
        for i in range(nx)
    ]
    mesh = bpy.data.meshes.new(image.stem)
    mesh.from_pydata(verts, [], faces)
    layer = mesh.uv_layers.new(name="print")
    for loop in mesh.loops:
        layer.data[loop.index].uv = uvs[loop.vertex_index]
    mesh.materials.append(paper(image))
    mesh.shade_smooth()
    page = bpy.data.objects.new(image.stem, mesh)
    bpy.context.collection.objects.link(page)
    page.modifiers.new("thickness", "SOLIDIFY").thickness = 0.008
    page.location, page.rotation_euler = where, (0, 0, math.radians(turn))


def light(
    where: tuple[float, float, float], size: float, power: float, color: tuple[float, float, float]
) -> None:
    data = bpy.data.lights.new("area", "AREA")
    data.size, data.energy, data.color = size, power, color
    lamp = bpy.data.objects.new("area", data)
    bpy.context.collection.objects.link(lamp)
    lamp.location = where
    lamp.rotation_euler = (Vector((1.8, 0, 0)) - Vector(where)).to_track_quat("-Z", "Y").to_euler()


def main() -> None:
    args = sys.argv[sys.argv.index("--") + 1 :]
    sheets, out, draft = Path(args[0]), args[1], "--draft" in args
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.get_devices()
    for device in prefs.devices:
        device.use = device.type == "METAL"
    scene.cycles.device = "GPU"
    scene.cycles.samples = 48 if draft else 320
    scene.render.resolution_x, scene.render.resolution_y = 3200, 1340
    scene.render.resolution_percentage = 50 if draft else 100
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - High Contrast"
    scene.view_settings.exposure = 0.45
    scene.world = bpy.data.worlds.new("studio")
    scene.world.use_nodes = True
    back = scene.world.node_tree.nodes["Background"]
    back.inputs["Color"].default_value, back.inputs["Strength"].default_value = (
        (0.8, 0.88, 1.0, 1),
        0.34,
    )

    table = bpy.data.materials.new("table")
    table.use_nodes = True
    shader = table.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = srgb(TABLE)
    shader.inputs["Roughness"].default_value = 0.8
    shader.inputs["Specular IOR Level"].default_value = 0.1
    mesh = bpy.data.meshes.new("table")
    mesh.from_pydata([(-30, -30, 0), (30, -30, 0), (30, 30, 0), (-30, 30, 0)], [], [(0, 1, 2, 3)])
    mesh.materials.append(table)
    bpy.context.collection.objects.link(bpy.data.objects.new("table", mesh))

    # One profile, a different document for every job: the letter and two CVs under the one in front.
    sheet(sheets / "modern_letter.png", (3.55, 0.34, 0.01), -22, 0.16)
    sheet(sheets / "executive_banner.png", (2.8, 0.3, 0.04), -12, 0.14)
    sheet(sheets / "dark_sidebar.png", (2.02, 0.16, 0.07), -3, 0.14)
    sheet(sheets / "modern_two_column.png", (1.2, -0.06, 0.1), 7, 0.2)

    light((-5.0, 4.6, 7.6), 2.4, 1150, (1.0, 0.96, 0.9))
    light((7.0, -3.0, 5.0), 4.0, 80, (0.86, 0.92, 1.0))
    data = bpy.data.cameras.new("camera")
    data.lens = 46
    camera = bpy.data.objects.new("camera", data)
    bpy.context.collection.objects.link(camera)
    aim, pitch, distance = Vector((0.25, -0.02, 0)), math.radians(56), 11.4
    camera.location = aim + Vector((0, -math.cos(pitch), math.sin(pitch))) * distance
    camera.rotation_euler = (aim - camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera
    scene.render.filepath = str(Path(out).resolve())
    bpy.ops.render.render(write_still=True)


main()
