"""Runs inside Blender on a copy of a base model. Make it a character file in Dolly's convention:

    blender -b copy.blend --python character_from_base.py -- "Mira"

- one top-level collection named after the character holding everything that is the character (rig, body, head,
  hair...), which is what shots link;
- the base file's own working objects (preview cameras, lights, ground planes) moved to a top-level `Scene`
  collection, which is never linked (the same rule as sets).
Hidden top-level collections (e.g. an unused costume) go inside the character collection, still hidden. A preview
animation on the rig is unassigned (kept in the file as a clip). Nothing about the look is changed.
"""
import sys

import bpy

name = sys.argv[sys.argv.index("--") + 1]
s = bpy.context.scene
working = bpy.data.collections.get("Scene") or bpy.data.collections.new("Scene")
if working.name not in [c.name for c in s.collection.children]:
    s.collection.children.link(working)
char = bpy.data.collections.new(name)
s.collection.children.link(char)
layers = {lc.collection.name: lc for lc in s.view_layers[0].layer_collection.children}
for c in [c for c in s.collection.children if c not in (working, char)]:
    excluded = layers.get(c.name) and layers[c.name].exclude
    s.collection.children.unlink(c)
    char.children.link(c)
    if excluded:
        c.hide_viewport = c.hide_render = True
for o in list(s.collection.objects):                    # loose objects at the top go with the character
    s.collection.objects.unlink(o); char.objects.link(o)


def is_working(o):
    return o.type in ("CAMERA", "LIGHT") or "preview" in o.name.lower()


for coll in [char, *char.children_recursive]:
    for o in list(coll.objects):
        if is_working(o):
            coll.objects.unlink(o)
            if o.name not in working.objects:
                working.objects.link(o)
# a base's preview animation (e.g. a walk cycle keyed on the rig's position) would pin the character wherever a shot
# puts it: unassign object-level actions, but keep them in the file (fake user) so they stay available as clips
kept = []
for o in char.all_objects:
    ad = o.animation_data
    if o.type == "ARMATURE" and ad and ad.action:
        ad.action.use_fake_user = True
        kept.append(ad.action.name)
        ad.action = None
bpy.ops.wm.save_mainfile(compress=True)
print("DOLLY_CHARACTER_OK", name, "kept actions:", kept)
