# SPDX-License-Identifier: GPL-3.0-or-later
"""Make Bake Groups only sorts objects into collections. No object may leave or enter a scene."""
import bpy

import helpers
from om3d_asset_prep import bake
from om3d_asset_prep import naming


class BakeGroups(helpers.SceneTest):
    def pair(self, name="SM_Crate", col=None):
        return [helpers.cube(f"{name}_{role}", col=col) for role in ("low", "high")]

    def groups(self, scene=None, move=False):
        """Press the button in a scene. Returns its 'Bake Groups' collection."""
        scene = scene or bpy.context.scene
        bpy.context.window.scene = scene
        st = scene.om3d_bake_prep
        st.scope, st.groups_move = "ALL", move
        helpers.update()
        bpy.ops.om3d.bake_groups()
        helpers.update()
        (root,) = [c for c in scene.collection.children_recursive if c.name.startswith("Bake Groups")]
        return root

    def content(self, root):
        """{group: [object names]}"""
        return {c.name.split(".")[0]: sorted(o.name for o in c.objects) for c in root.children}

    CRATE = {"SM_Crate": ["SM_Crate_high", "SM_Crate_low"]}
    BARREL = {"SM_Barrel": ["SM_Barrel_high", "SM_Barrel_low"]}

    def assertInScene(self, *objs, scene=None):
        for obj in objs:
            self.assertIn(obj, list((scene or bpy.context.scene).objects), obj.name)


class SeveralScenes(BakeGroups):
    def test_each_scene_gets_its_own_groups(self):
        for move in (False, True):
            with self.subTest(move=move):
                helpers.empty_scene(self)
                self.pair("SM_Crate", helpers.add_collection("Crates"))
                other = bpy.data.scenes.new("Other")
                self.pair("SM_Barrel", other.collection)
                for _ in range(2):   # the second press rebuilds the groups
                    crate, barrel = self.groups(self.scene, move), self.groups(other, move)
                    self.assertNotEqual(crate, barrel)
                    self.assertEqual(self.content(crate), self.CRATE)
                    self.assertEqual(self.content(barrel), self.BARREL)
                    self.assertEqual({o.name for o in self.scene.objects}, set(self.CRATE["SM_Crate"]))
                    self.assertEqual({o.name for o in other.objects}, set(self.BARREL["SM_Barrel"]))

    def test_moving_objects_does_not_take_them_out_of_another_scene(self):
        objs = self.pair(col=helpers.add_collection("Crates"))
        other = bpy.data.scenes.new("Other")
        for obj in objs:
            other.collection.objects.link(obj)
        self.assertEqual(self.content(self.groups(self.scene, move=True)), self.CRATE)
        self.assertInScene(*objs)
        self.assertInScene(*objs, scene=other)

    def test_moving_does_not_empty_a_collection_that_is_shown_somewhere_else(self):
        """In another scene, like a turntable, or through a collection instance."""
        for where in ("scene", "instance"):
            with self.subTest(where):
                helpers.empty_scene(self)
                shown, own = helpers.add_collection("Crates"), helpers.add_collection("Barrels")
                self.pair("SM_Crate", shown)
                self.pair("SM_Barrel", own)
                other = bpy.data.scenes.new("Turntable")
                if where == "scene":
                    shelf = bpy.data.collections.new("Shelf")
                    other.collection.children.link(shelf)
                    shelf.children.link(shown)
                else:
                    stand = helpers.add_object("Stand", None, other.collection)
                    stand.instance_type, stand.instance_collection = "COLLECTION", shown
                for _ in range(2):
                    self.assertEqual(self.content(self.groups(self.scene, move=True)),
                                     {**self.CRATE, **self.BARREL})
                    self.assertEqual({o.name for o in shown.objects}, set(self.CRATE["SM_Crate"]))
                    self.assertEqual(list(own.objects), [])
                pairs = bake.find_pairs(self.scene.objects, naming.Convention(), check=False).pairs
                _root, made, stayed = bake.write_bake_groups(self.scene, pairs, move=True)
                self.assertEqual((made, stayed), (2, ["Crates"]))   # what the button reports


class Rebuild(BakeGroups):
    """Pressing the button again rebuilds the groups it made last time."""

    def test_the_artists_own_collections_are_kept(self):
        col = helpers.add_collection("Crates")
        low, high = self.pair(col=col)
        root = self.groups()
        self.assertEqual(self.content(root), self.CRATE)
        self.assertEqual(set(col.objects), {low, high})
        self.assertEqual(self.groups(), root)

    def test_groups_the_artist_put_in_another_collection_stay_there(self):
        self.pair()
        root = self.groups()
        shelf = helpers.add_collection("Shelf")
        shelf.children.link(root)
        self.scene.collection.children.unlink(root)
        self.assertEqual(self.groups(), root)
        self.assertEqual(list(shelf.children), [root])
        self.assertNotIn(root, list(self.scene.collection.children))

    def test_a_moved_object_that_is_no_longer_paired_stays_in_the_scene(self):
        low, high = self.pair(col=helpers.add_collection("Crates"))
        bpy.context.view_layer.objects.active = low
        bpy.ops.rigidbody.object_add()   # puts it in a collection that is in no scene
        self.pair("SM_Barrel")
        self.groups(move=True)
        low.name = "Old Crate"
        self.assertEqual(self.content(self.groups(move=True)), self.BARREL)
        self.assertInScene(low, high)
        self.assertIn(low, list(bpy.data.collections["RigidBodyWorld"].objects))

    def test_a_collection_inside_a_bake_group_stays_in_the_scene(self):
        self.pair()
        root = self.groups()
        bolts = helpers.add_collection("Bolts", parent=root.children[0])
        bolt = helpers.cube("bolt", col=bolts)
        self.groups()
        self.assertInScene(bolt)

    def test_a_bake_group_dragged_into_another_one_is_rebuilt_too(self):
        self.pair()
        low, high = self.pair("SM_Barrel")
        root = self.groups(move=True)
        crate, barrel = (root.children[n] for n in ("SM_Crate", "SM_Barrel"))
        root.children.unlink(barrel)
        crate.children.link(barrel)
        low.name = "Old Barrel"
        root = self.groups(move=True)
        self.assertEqual([c.name for c in root.children], ["SM_Crate"])
        self.assertInScene(low, high)


class LinkedAssets(BakeGroups):
    """Objects and collections from another .blend can't be changed."""

    def library(self, *ids):
        path = self.path("lib.blend")
        bpy.data.libraries.write(path, set(ids))
        helpers.empty_scene(self)
        return path

    def link(self, path, kind, name):
        with bpy.data.libraries.load(path, link=True) as (_there, here):
            setattr(here, kind, [name])
        return getattr(here, kind)[0]

    def test_objects_in_a_linked_collection_are_grouped_and_stay_in_it(self):
        col = helpers.add_collection("Crates")
        self.pair(col=col)
        path = self.library(col)
        for move in (False, True):
            with self.subTest(move=move):
                helpers.empty_scene(self)
                col = self.link(path, "collections", "Crates")
                self.scene.collection.children.link(col)
                self.assertEqual(self.content(self.groups(move=move)), self.CRATE)
                self.assertEqual(len(col.objects), 2)

    def test_a_local_object_with_the_name_of_a_linked_one_is_not_lost(self):
        path = self.library(*self.pair())
        linked = self.link(path, "objects", "SM_Crate_low")
        self.scene.collection.objects.link(linked)
        low, high = self.pair()
        self.groups(move=True)
        self.assertInScene(linked, low, high)

    def test_linked_bake_groups_are_left_alone(self):
        self.pair()
        path = self.library(self.groups())
        theirs = self.link(path, "collections", "Bake Groups")
        self.scene.collection.children.link(theirs)
        self.pair("SM_Barrel")
        st = self.scene.om3d_bake_prep
        st.scope = "ALL"
        helpers.update()
        bpy.ops.om3d.bake_groups()
        ours = [c for c in self.scene.collection.children if c.library is None]
        self.assertEqual([self.content(c) for c in ours], [{**self.BARREL, **self.CRATE}])
        self.assertEqual(self.content(theirs), self.CRATE)
