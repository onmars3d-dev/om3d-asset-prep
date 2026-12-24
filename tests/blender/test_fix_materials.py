# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene Prep: Remove Empty Material Slots."""
import bpy

import helpers


class RemoveEmptySlots(helpers.SceneTest):
    """The empty slot goes, and every face keeps the material it shows."""

    def make(self, *slots):
        """A cube with these slots: 'Name' or None on the mesh, ('Name',) or (None,) on the object.
        Its six faces go round the slots that have a material, so an empty slot has no faces."""
        obj = helpers.cube("SM_Crate_low")
        for slot in slots:
            obj.data.materials.append(None if isinstance(slot, tuple) else self.material(slot))
        for i, slot in enumerate(slots):
            if isinstance(slot, tuple):
                obj.material_slots[i].link = "OBJECT"
                obj.material_slots[i].material = self.material(slot[0])
        filled = [i for i, s in enumerate(obj.material_slots) if s.material is not None]
        for i, face in enumerate(obj.data.polygons):
            face.material_index = filled[i % len(filled)]
        helpers.update()
        return obj

    def material(self, name):
        return name and (bpy.data.materials.get(name) or bpy.data.materials.new(name))

    def slots(self, obj):
        return [(s.material and s.material.name, s.link) for s in obj.material_slots]

    def faces(self, obj):
        """The material each face shows."""
        shown = [obj.material_slots[f.material_index].material for f in obj.data.polygons]
        return [m and m.name for m in shown]

    def test_a_material_on_the_object_stays_when_an_earlier_slot_goes(self):
        obj = self.make("Wood", None, ("Red",))
        before = self.faces(obj)
        self.assertEqual(self.fix_only(fix_slots=True),
                         "Materials: SM_Crate_low: removed 1 empty slot(s)")
        self.assertEqual(self.slots(obj), [("Wood", "DATA"), ("Red", "OBJECT")])
        self.assertEqual(self.faces(obj), before)

    def test_slots_on_the_mesh_and_on_the_object_in_turns(self):
        obj = self.make(None, ("Red",), "Wood", None, (None,), ("Blue",), "Steel")
        before = self.faces(obj)
        self.fix_only(fix_slots=True)
        self.assertEqual(self.slots(obj), [("Red", "OBJECT"), ("Wood", "DATA"), (None, "OBJECT"),
                                           ("Blue", "OBJECT"), ("Steel", "DATA")])
        self.assertEqual(self.faces(obj), before)
