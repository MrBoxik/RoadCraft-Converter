"""Fit linked ladder chains to an exported single-tyre mesh."""
import math

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def fit_chains(tire, material):
    points = np.array([v.co[:] for v in tire.data.vertices])
    faces = [tuple(p.vertices) for p in tire.data.polygons]
    surface = BVHTree.FromPolygons([Vector(p) for p in points], faces, all_triangles=True)
    radius = float(np.linalg.norm(points[:, :2], axis=1).max())
    low, high = np.quantile(points[:, 2], [.02, .98])
    low, high = low + (high-low)*.12, high - (high-low)*.12
    vertices, quads = [], []

    def link(theta, z, along, across):
        normal = Vector((math.cos(theta), math.sin(theta), 0))
        start = normal * (radius + .1) + Vector((0, 0, z))
        hit, *_ = surface.ray_cast(start, -normal, radius + .1)
        if hit is None:
            return
        center = hit + normal * .009
        along, across = Vector(along), Vector(across)
        cross = along.cross(across).normalized()
        first = len(vertices)
        for i in range(8):
            c, s = math.cos(i*math.tau/8), math.sin(i*math.tau/8)
            outward = c*along+s*across
            for j in range(4):
                t = j*math.tau/4
                vertices.append(center+.024*c*along+.012*s*across+.0045*(math.cos(t)*outward+math.sin(t)*cross))
        for i in range(8):
            for j in range(4):
                quads.append(tuple(first+x for x in (i*4+j, ((i+1)%8)*4+j, ((i+1)%8)*4+(j+1)%4, i*4+(j+1)%4)))

    # The native compiler may split every corner at UV seams and normal
    # boundaries. Budget by triangulated corners rather than Blender vertices.
    link_budget = (65534 - 3*len(faces)) // (32*6)
    if link_budget < 24:
        return None
    # Large jumps in axial spacing separate the two disconnected tyre treads.
    axial = np.unique(np.round(points[:, 2], 3))
    gaps = np.flatnonzero(np.diff(axial) > .14*(high-low))
    spans = [part for part in np.split(axial, gaps+1) if len(part) >= 4]
    if len(spans) != 2 or any(np.ptp(span) < .15*(high-low) for span in spans):
        spans = [np.array([low, high])]
    per_tread = link_budget // len(spans)
    rings = min(88, per_tread//4)
    rungs = min(12, (per_tread-2*rings)//4)
    if rungs < 2:
        return None
    for span in spans:
        start, end = np.quantile(span, [.14, .86])
        for z in (start, end):
            for i in range(rings):
                t = i*math.tau/rings
                link(t, z, (-math.sin(t), math.cos(t), 0), (0, 0, 1) if i%2 else (math.cos(t), math.sin(t), 0))
        for i in range(rungs):
            t = i*math.tau/rungs
            for j, z in enumerate(np.linspace(start, end, 4)):
                link(t, float(z), (0, 0, 1), (math.cos(t), math.sin(t), 0) if j%2 else (-math.sin(t), math.cos(t), 0))
    if len(quads) < 32*12:
        return None
    mesh = bpy.data.meshes.new('chain_links')
    mesh.from_pydata(vertices, [], quads)
    mesh.materials.append(material)
    mesh.update()
    uv = mesh.uv_layers.new(name='map1')
    for i, face in enumerate(mesh.polygons):
        u,v=(i//4)%8,i%4
        for loop, point in zip(face.loop_indices, [(u/8,v/4),((u+1)/8,v/4),((u+1)/8,(v+1)/4),(u/8,(v+1)/4)]):
            uv.data[loop].uv=point
    obj=bpy.data.objects.new('chain_links',mesh)
    bpy.context.collection.objects.link(obj)
    return obj
