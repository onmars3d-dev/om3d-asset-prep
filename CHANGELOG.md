# Changelog

## Unreleased

- Names and messages that are too long for the sidebar go over two lines. Before, Blender cut them short: the issue list said "Non-manifold geom...", "Loose verts and edg..." and "Hard edges, no UV s...", and more names were cut next to a large count or with Line Width set to Thick in the preferences.
- The same goes for Drop _low From Names in the Unreal preset, the rows in Name Pairs that say why an object keeps its name, the line with the number of pairs, the reason a file could not be written, and a naming convention with a long prefix or suffixes.
- In the list of Find Pairs, the number of highs goes below the name when there is no room for both in one line.
- Names with enough room stay on one line, and when you make the sidebar wider the others go back to one line too.

## 0.8.0

### After updating

- If you export with Triangulate on, export your lows, highs and game meshes again before the next bake. Their normals could be off, see Batch Export and Export for Baking below.
- Parts that are parented with Ctrl+P can have a hidden scale when Fix in 0.7.1 applied the scale of their parent. They look right and their own scale says 1, so Check Scene can't list them. To repair them, run Fix once with Flatten Hierarchy ticked, then parent them again.
- Rename to Convention and Name Pairs give other names than 0.7.1 for LODs, accents, extra highs and collections that start with the prefix. Look at the preview first when the asset is already in Unreal.
- **Delete Unused Materials now starts unticked**, and its tooltip says it works on the whole file, not only on the scope. Tick it when you want it.
- Make Bake Groups gives every scene its own Bake Groups collection. Before, all scenes in a file shared one, so pressing the button in a second scene deleted the first scene's groups and put objects in the wrong scene. If two scenes in a file already share one, unlink it from one of them by hand.
- A collection that already has the prefix in its name gives the right asset name: `SM_Crate` is the asset Crate in Batch Export with Group By Collection, in Rename to Convention and in Name Pairs, and so is `SM_Crate` typed in the Asset field. Before, the prefix counted twice (`SM_Crate/SM_SM_Crate.fbx`, `SM_SMCrate_Lid_low`). Those files are now called `Crate/SM_Crate.fbx`, so delete the old ones and import the new one in their place.

### Check Scene and Live

- Overlapping verts no longer lists the rows of a thin bevel, and now does list two verts in the same place when an edge joins them. The check also no longer freezes on a mesh with a dense part that was scaled to nothing: 10,000 verts took about 20 seconds, and 20,000 loose ones three minutes.
- Overlapping verts and faces, T-verts and collapsed faces are found at the same size whatever the object's scale, and Fix uses the same rule. Before, verts on top of each other went unnoticed on meshes imported in centimetres (scale 0.01), and on meshes with a scale of 100 small faces counted as collapsed, so Fix could remove them.
- Overlapping faces finds every pair within the Overlap Tolerance. Before, two faces that lay a little apart were found or missed depending on their position. A tolerance of 0 no longer stops Check Scene with a Python error.
- Overlapping UVs lists every face that lies under a very large one. Before, only the first of them was listed. The check is also three times as fast on dense meshes.
- T-verts finds the verts along a side that is much longer than the others. Before, a big wall next to a strip cut into 100 pieces showed none of the 99 T-verts between them. A vert closer than the Overlap Tolerance to the end of a side is only listed under Overlapping verts now, no longer as a T-vert too. When a very short edge joins it to that end, it is in neither list.
- In Edit Mode, Hard edges, no UV seam lists the same edges as in Object Mode. Before, hard edges from Shade Auto Smooth left the list when you pressed Tab, and edges between flat shaded faces that lie in one plane were added.
- Check Scene leaves the UVs of Unreal collision meshes alone (`UCX_`, `UBX_` and so on). Before, each one was listed as an error for having no UV map, a plain box was listed for hard edges without a UV seam, and Batch Export repeated the warning.
- Check Scene no longer stops with a Python error on a mesh with broken coordinates (values that are no numbers).
- Live follows an object that gets another name, by hand or from a button in the issue list. Before, the old name stayed in the list and Live no longer saw what you did to the object until the next Check Scene. A mesh you delete leaves the list too, and isn't counted in the line above it any more.
- Ctrl+Z and redo bring the green highlight back as it was, together with the issue list, and Live goes on from there. Before, after Fix and then undo, the highlight kept showing the fixed mesh on top of the un-fixed one.
- Ctrl+Z after a fix brings the issue list back as it was. Before, Check Scene, Find Pairs, the Name Pairs preview and the exports added no undo step, so one Ctrl+Z emptied their lists too.
- With Live Update off, the green highlight now follows an object you move. Before, it stayed behind at the old position until the next check.
- The highlight has the color of its swatch. Before, it was drawn lighter: orange came out yellow.
- Moving an object with thousands of highlighted faces no longer stutters. The highlight is built again for every step of the move, and with 20,000 marked faces that takes 1 ms now where it took 35.

### Fix

- Fix no longer changes the shape of a rotated child whose parent has uneven scale. Applying the parent's scale leaves the child as it was. Remove Group Empties and Flatten Hierarchy keep the parent when unparenting would straighten the child, and list it.
- When Fix applies the rotation and scale of a mesh, children that were parented to it with Ctrl+P keep the right rotation and scale, as with Blender's own Apply. Before, the child of a mesh with scale 0.01 got a mesh 100 times too small and really had a scale of 100, while its own fields said 1. With parts parented to each other in a row that grew at every step and the last ones moved: the finger of a 1.5 m robot by almost 6 cm. A child with a shared mesh was skipped instead, and was left with a scale of 0.01 that it didn't have before. Files that were fixed with 0.7.1 can still have such parts, see After updating above.
- Fix keeps custom normals pointing the same way when it applies a mirrored or uneven scale.
- Fix skips and lists animated objects (keyframes, NLA strips or drivers) and the parents of animated children, instead of applying their transforms. Before, the keys wrote the old scale and rotation back on the next frame change, on top of the changed mesh.
- Fix skips and lists objects that have constraints or are parented to a vertex, and the parents of children parented to a vertex. Before, applying a transform or moving the origin could move them. A child with constraints stays where it is when its parent is fixed; Remove Group Empties and Flatten Hierarchy leave it under its parent and list it.
- With the scope All, Check Scene, Fix and Batch Export leave out the hidden objects that a rig draws its controls with. Before, Fix applied their scale and renamed them. On a Rigify character that changed how 37 of the 220 controls look, and Delete Loose Geometry emptied 38 of them.
- Remove Group Empties and Flatten Hierarchy leave parts on the bones of a rig. Before, a car that was rigged with OM3D Car Rig came off its rig, because each bone carries its parts with an empty. Check Scene no longer lists those empties under Group empties, and Flatten lists what stays on its bone.
- Fix skips and lists objects whose modifiers depend on their rotation, scale or origin (Mirror, Array and most others), because applying a transform or moving the origin changed their shape. Bevel, Solidify and Weld are only skipped when a scale would be applied. Subdivision, Weighted Normal, Triangulate, Edge Split, Armature and Shade Auto Smooth are safe and don't get in the way. A mesh that another object uses in a modifier or constraint is skipped too. That includes Geometry Nodes, also when the mesh is picked inside the node group or through a collection. Such objects keep showing up under unapplied rotation or scale until you apply the modifier.
- Boolean cutters and Shrinkwrap targets are the exception: Fix applies their rotation and scale, or moves their origin, when the object that uses them keeps its shape. It tries this on copies first. It still skips and lists a cutter that lies exactly flush with the surface, when rounding would bring back a face that was cut away, and a Shrinkwrap target when its scale would change the offset.
- Fix no longer stops half way when one object has a scale of 0 on an axis. That object is skipped and listed, and the rest are fixed.
- Objects that are disabled in viewports or in an excluded collection keep their place in a reopened file. Before, the add-on read them as sitting at the world origin: Fix moved such a child there for good when it fixed the parent, Reset after Explode lost its position, Name Pairs matched it to the wrong low, and Batch Export wrote it in the wrong spot. Fix also moved children that are only in another scene.
- Merge by Distance no longer collapses thin bevels and other very short edges. It merges what the Overlapping verts check lists.
- Merge by Distance, Delete Loose Geometry and Remove Collapsed Faces keep children on their vertex. When a child is parented to a vertex of the mesh, or a Hook modifier is assigned to some, and the cleanup would give those verts another number, the mesh is skipped and listed. Before, the child jumped to another vertex and the hook pulled other verts.
- Remove Empty Material Slots keeps the materials that are set on the object (slot set to Object). Before, removing an empty slot above such a slot took its material off, and its faces showed another one or none.
- Preview lists what Fix will really do when one fix leads to the next. Before, it left out the children that get the scale of their parent or of a removed group empty, it listed Flatten for objects that no longer had a parent, it called a name taken that a removed empty gives up, and it counted loose verts that Fix deletes when it looked at the origin. Preview and Fix are also faster in scenes with thousands of objects in groups.
- Preview leaves you in the mode you were in. Before, it took you out of Edit Mode, Sculpt Mode and the paint modes.
- Fix and Preview no longer list an origin that is already in the right place. Before, with Origin set to Bottom Center or Bounds Center, objects some 10 m away from the world origin or with a scale like 0.01 came back in the list on every run, because of rounding. With World Origin that happened to children whose parent is far away, or was when they were parented, and their mesh moved a little each time.
- Fix and Check go by the Scope in the panel again on the next click after you change Scope in Adjust Last Operation. Before, Blender kept the changed one, so Fix could run on the whole scene while the panel said Selected. Batch Export and Export for Baking run from search or a shortcut no longer stay a dry run after a Dry Run.
- After a Fix with its own scope (from the redo panel or a script), the issue list covers the objects that were fixed. Before, it went back to the scope set in the panel.
- The Fix button on a single Collapsed faces issue now uses the Collapsed Face Threshold preference, like the main Fix button.
- The Fix confirm dialogs say what they will change: "Fix 214 visible objects?", "Triangulate n-gons on 3 objects?".

### Names

- LOD meshes named the way Batch Export wants them (`SM_Crate_low_LOD1`) are no longer flagged as off the convention, and Rename to Convention leaves them alone. Other LOD names keep their level: `lid_LOD1` in a collection called Crate becomes `SM_Crate_Lid_low_LOD1`. Before, Rename turned an LOD into a separate part and its file was no longer exported. The LOD number is found after any separator, so `GEO-Crate-Lid-lo-LOD1` works with your own prefix, separator and suffixes.
- Rename to Convention keeps matching lows and highs together. `Crate_low` and `Crate_high` in a collection called Crate become `SM_Crate_low` and `SM_Crate_high` instead of two different part numbers, and an extra high keeps its tag: `SM_Crate_Lid_Left_high_Bolts` becomes `SM_Crate_LidLeft_high_Bolts`. The new names differ from what 0.7.1 gave.
- Rename to Convention goes by the last low or high word in a name: `high_shelf_low` is a low. Before, any `high`, `hi` or `hp` in the name made it a high.
- The Rename to convention button of an issue only uses the Asset name you typed while Rename to Convention is ticked, and its dialog names that asset. Before, a name typed earlier still counted after you unticked it, and the objects of another prop were named after it.
- Rename to Convention and Name Pairs keep names with accents readable: `Kühlschrank` becomes `Kuhlschrank` and `Größe` becomes `Grosse`. Before, the letter was thrown away and the word was split there (`KHlschrank`). Names in other scripts still become part numbers. The new names differ from what 0.7.1 gave.
- Your own Low Suffix, High Suffix and Separator from the add-on preferences now work in old names and for LODs and collision meshes too. Before, with the suffixes `lowres` and `highres`, Rename to Convention turned `lid_highres` into a low (`SM_Crate_LidHighres_lowres`). With `-` as separator, Batch Export skipped `SM_Crate-low-LOD1` and left `UCX_SM_Crate_01` out of the file. An LOD can have any character in front of it now, also `lid-LOD1` or `lid LOD1`.
- Name Pairs leaves Unreal collision meshes (`UCX_`, `UBX_` and so on) and LODs (`_LOD1` and up) alone and lists them. Before, it named them like lows: `UCX_SM_Crate_01` became `SM_Crate_UCXSMCrate_low`, so Unreal no longer saw it as collision, and an LOD could take the high away from the real low. `lid_LOD0` now becomes `SM_Crate_Lid_low` instead of `SM_Crate_LidLOD0_low`.
- Name Pairs leaves a one-piece prop alone when it already fits the convention. Before, `SM_Crate_low` became `SM_Crate_Crate_low`.
- Name Pairs works when the collection for the lows sits inside the one for the highs, or the other way round. Before, the inner objects counted twice: with `Robot low` inside `Robot`, the lows were renamed `SM_Robot_Body_high_02` and no low was left.
- The Name Pairs preview only says "was ..." for names that change.
- Rename Pairs works when a collection holds an object linked from another .blend. Linked objects keep their names and are listed as "linked, not renamed". Before, it stopped with a Python error and left other objects with names like `__om3d_rename_0`.
- Match Mesh Data Names works when a deleted object left a mesh with that name behind. Before, the name counted as taken until you saved and reopened the file.

### Explode and bake groups

- Explode and Reset only touch an object's location, and Reset puts back the exact old value. Before, Reset rewrote rotation and scale numbers (270 degrees became -90, a mirrored object read as mirrored on all axes), and an object parented to a vertex or a path ended up somewhere else.
- Explode leaves a pair where it is when one of its objects has constraints, is animated, is a library override or has a scale of 0, and names the object. The other pairs line up beside it. Before, such an object could end up somewhere else after Reset, or after you saved the exploded file and opened it again.
- Explode takes Boolean cutters, mirror objects and other helper objects along with the pair that uses them, so an exploded part keeps its shape. Before, a cutter stayed behind and the cut was missing, in the bake file too. When a cutter can't move along, for example because it cuts another part as well, the pair stays where it is and Explode names it. A mirror object that several pairs share still stays behind.
- Explode tells you when a high stays behind because it is hidden or not selected, and Find Pairs lists it as a problem until you press Reset. Before, a hidden `SM_Crate_Lid_high_Bolts` stayed at the old place without a word, and could end up there in the bake file.
- Move Into Groups no longer takes objects out of other scenes or out of a rigid body simulation, and no longer stops with a Python error on assets linked from another .blend. A collection that another scene or a collection instance shows too keeps its objects, and the button names it. A collection you put inside a bake group stays in the scene when you press Make Bake Groups again.

### Batch Export and Export for Baking

- Substance, Marmoset and Export for Baking files now keep weighted and custom normals when Triangulate is on. Before, triangulating bent them by 10 degrees or more on beveled shapes, so the bake didn't match the game mesh. If you baked lows with weighted or custom normals from triangulated files, export and bake them again.
- In Blender 4.5 and newer, exported meshes keep the normals you see in the viewport when they are only shaded smooth or flat, too. Before, Triangulate changed them around faces that aren't quite flat (10 degrees on a twisted strap), so the bake didn't fit the game mesh there, and a smooth part with an unapplied uneven scale came out shaded differently than in Blender. Export such lows and highs again before your next bake, and the game mesh with them.
- Batch Export of a mirrored object (negative scale) keeps its weighted and custom normals too.
- Batch Export and Export for Baking skip and list objects that are disabled in viewports or in an excluded collection when they have modifiers, shape keys or constraints. Blender can't apply those while the object is off, so a high with a Subdivision modifier was written as its bare cage. Turn the object or its collection on before you export. Objects hidden with H export as before.
- Batch Export measures Bottom Center and Bounds Center from the mesh itself. Before, an object with unapplied rotation got a pivot that was off: a sphere turned 45 degrees floated above the ground in Unreal. If you already placed such an asset in a level, check its placement after you reimport it.
- Batch Export uses the materials set on the object (slot set to Object) instead of the mesh's own. Before, instances with their own colors all came out with the base material.
- Substance, Marmoset and Export for Baking no longer stop with a Python error when one of the objects is linked from another .blend. Before, one linked asset cancelled the whole batch.
- Batch Export stops with an error when two assets would write the same file, for example `SM_Crate_low` and `SM_crate_Lid_low`, or collections `Props/Old` and `Props_Old`. Before, the second file replaced the first and both were listed as exported. Rename one of them and export again. The same goes for the low and high file of one asset when your own Low Suffix and High Suffix differ only in upper and lower case, like `lo` and `LO`.
- Batch Export with Group By Collection writes the same files before and after Make Bake Groups. Before, a bake group could take the place of your own collection, depending on the alphabet, and one asset came out as a file per part (`SM_SM_Gun_Barrel.fbx`). Rename to Convention made the same mistake with the asset name. Objects that are only in a bake group, after Move Into Groups, go by the asset in their name.
- Batch Export with Group By Collection knows a high by the words in its name (`lid_high`, `Body_HP`), also when the name is off the convention. Before, such a high went into the Unreal file, and into the low file of the bake presets, without a word. Now the Unreal preset skips and lists it, and the bake presets put it in the high file.
- Batch Export, Group By Collection: a collection name with a slash or other path character (`Props/Old`) no longer puts the FBX in a stray subfolder. The file is named `SM_Props_Old.fbx`, matching its folder.
- Batch Export lists curves, text, surfaces, metaballs and collection instances as skipped, in Dry Run, in the panel and in the log. Before, a cable made from a curve was missing from the file without a word. Convert it to a mesh first. A curve that is only a path is not listed.
- In Blender 4.5 and newer, Batch Export and Export for Baking warn when an object shows instances, from Geometry Nodes, particles or its Instancing settings. Only the object's own mesh goes into the file, and before you weren't told: bolts scattered with Geometry Nodes were missing. Add a Realize Instances node, or use Make Instances Real.
- Export for Baking lists what it leaves out, in the panel and in the log: lows without a high, highs without a low, meshes that aren't named for baking, and curves and text that have to be converted to a mesh first. Before, a low without a high was missing from the low file and the result didn't say so.
- Merge Extra Highs keeps a high without a material apart from the others. Before, it came out with the first material of another high, so in a bake with IDs from material color the body got the color of its bolts. Its faces now have a material called `NoMaterial` in the FBX.
- The Unreal preset warns when pairs are still exploded, in Dry Run and after an export. Before, the asset went out in pieces without a word.
- The Unreal preset no longer repeats Scene Prep warnings about highs, since it doesn't export them.
- When an FBX can't be written, the panel, the message and the log say why in one line: `Crate\SM_Crate.fbx: read-only or open in another program`. The other files are written as before. Before, you got a whole Python traceback, spread over a dozen rows in the panel.
- Reset Preset sticks when you restart Blender. Before, Blender didn't save it on exit, so your old preset settings were back the next time. In Blender 4.5 the same happened to settings you changed in the panel.
- Export, Export for Baking, Rename Pairs and the buttons that select objects now wait while OM3D Retopo Draw is running ("Exit Retopo Draw first"), as Fix and Find Pairs did already. They leave Edit Mode, which replaced the mesh you were drawing on. The messages now call the tool Retopo Draw instead of Topo Draw.

### Speed

- Check Scene takes about half the time on dense scenes: 7 seconds instead of 15 for a full character.
- Check Scene shows a percentage at the mouse pointer while it works.
- Overlapping faces no longer freezes Blender on a flat mesh that was duplicated in place. A floor of 3,600 faces took almost two minutes, now it takes a fraction of a second.
- Name Pairs is much faster on dense meshes and on assets with many parts. 300 lows and 300 highs took half a minute, now they take less than a second. The matches are the same.
- Fix no longer freezes in scenes with several hundred objects when Live is on. Fixing 800 objects took about 17 seconds and now takes under one, the same as with Live off.
- The viewport stays smooth after Check Scene in scenes with a thousand objects or more. The highlight looked up every checked object by name on each redraw, even clean ones. Now it goes over the scene once, and does nothing when there is nothing to highlight.
- Live no longer reads meshes over 50,000 faces after every edit. With a dense high in the scene, each sculpt stroke froze Blender for seconds. Scale, rotation, names and materials are still followed; the mesh issues stay as they were, and a line in the panel tells you to run Check Scene again.
- Live Update is faster when you only move or rotate an object. That can't change what is wrong with a mesh, so only the object-level checks (scale, rotation, names) run again and the mesh results are kept. Before, every mesh check ran again after each move.
- On Blender 5.3, Live no longer adds a short stutter to every edit in Edit Mode when there are heavy meshes in the scene. Next to 13 million faces it was a tenth of a second per edit.
- After Fix, Check Scene and an export, Live no longer checks the objects a second time. An export changes nothing in the scene, but its copies have the names of your objects for a moment, and Live took that for an edit: with a full character Blender froze for 7 seconds after each one.
- Explode, Reset, Make Bake Groups and Stacked on Purpose only count overlapping UVs on lows that changed since the last count. With 100,000 faces in the lows, every click took 2.5 to 4 seconds. Find Pairs and Export for Baking always count again.

### Panel

- The issue list and the Dry Run buttons use the space of a normal-width sidebar better: counts are no longer cut off and nearly all issue names fit.
- Long notes take as many lines as they need. Before, Blender cut the middle out of them at the sidebar's normal width, and in the results of an export the name of the issue was the part that went missing ("Scene Prep Erro...ap on 1 object").
- The Export Folder field is no longer red when its path starts with `//`, like the default. Blender 4.5 and newer mark such a path as an error unless a setting says it can take one.

### For developers

- Internal: tests that need Blender live in `tests/blender/`. Its `run_blender_tests.py` says how to run them.
- Internal: the Name Pairs result list is written and read in one place (`name_rows.py`), with tests.
- Internal: the check report now lives in `report.py`. Check, Live, the per-issue Refresh and Fix buttons and Batch Export all go through it; the highlight code only draws.
- Internal: all naming rules now live in `naming.py`, with tests in `tests/` that run without Blender (`python -m unittest discover -s tests`). Moving them there changed no names.

## 0.7.1
- Hard edges, no UV seam now sees hard edges made by Shade Auto Smooth (the Smooth by Angle modifier). Before, those meshes passed the check with 0 hard edges.
- Overlapping UVs no longer freezes on stacked UVs. A 10,000 face mesh with every face stacked took about 19 seconds; it now takes a fraction of a second.
- Mesh cleanup (merge, delete loose, collapsed faces, triangulate, recalculate normals) and Remove Empty Slots now skip meshes shared by several objects, and list them, as the Fix description always said. Library overrides are treated like linked data.
- Explode and Reset: every object goes back exactly where it was, including a part parented to an object from another pair.
- Rename to Convention and Name Pairs keep an existing prefix and asset name out of the part name: `SM_Crate_Lid` becomes `SM_Crate_Lid_low`, not `SM_Crate_SMCrateLid_low`.
- Apply Rotation and Scale skips objects with a Multires modifier and lists them (use Object > Apply for those, which rescales the sculpt detail).
- Remove Group Empties leaves an empty alone when some of its children are outside the scope, or when a modifier or constraint uses it (a mirror object, for example).
- Batch Export hands its copies straight to the FBX exporter, so exporting from Local View can't write an empty file. Sculpt, Weight Paint and other modes are restored after export, and collection names are made safe to use as folder names.
- Remove collapsed faces uses the same threshold as the Collapsed faces check.
- Live update keeps working after a file is opened while a refresh was pending.
- Name Pairs results no longer break on object names that contain `|`.

## 0.7.0
- New check: Hard edges, no UV seam. Finds edges where the shading splits (sharp marks, flat faces, smooth by angle or imported custom normals) but the UVs don't, since every hard edge needs a UV seam for a clean normal map bake.

## 0.6.5
- Overlapping faces only counts faces that face the same way (z-fighting) or a face folded back over its neighbour. Separate parts touching back to back, and overlaps under 1% of a face, no longer count.

## 0.6.4
- Flipped normals confirms an inside-out shell with a ray test, so shells that fold through themselves aren't flagged by mistake.

## 0.6.3
- Scene Prep Reset link. Opening a file starts Scene Prep, Bake Prep and Batch Export with empty lists and clears the viewport highlight.

## 0.6.2
- Bake Prep Reset link and a Clear link for Batch Export results.

## 0.6.1
- Name Pairs shows close matches as a note to check instead of an error.

## 0.6.0
- Name Pairs: match highs to lows by position and rename both to the convention, with a preview and one undo step.

## 0.5.1
- Overlapping UVs fills its faces only while its row is open.

## 0.5.0
- Bake Prep: pairing by name with several highs per low, unmatched lists, per pair checks, Explode and Reset, bake group collections, export for Marmoset and Substance.
- Batch Export: one FBX per asset, Unreal, Substance and Marmoset presets, UCX collision and LOD files, dry run and export log.

## 0.4.x
- Overlapping UVs fills its faces in the highlight.
- Opening an issue shows only its highlight. The highlight follows local view and hidden objects.
- Overlapping verts tolerance scales with the mesh size. Overlapping UVs are counted per material.
- Refresh icon on every issue and a fix button inside issues that have a safe fix. Triangulate n-gons and Remove collapsed faces fixes.

## 0.3.x
- Fix mode with Preview, one undo step, and a grouped log of what changed and what was skipped.

## 0.2.x
- Checker set modeled on xView, viewport highlight, live refresh, tooltips, legend, per check toggles.

## 0.1.0
- Scene Prep check only.
