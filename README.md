# OM3D Asset Prep

A Blender add-on that takes a game asset from "imported and messy" to "baked and exported" the same way every time. It checks the scene for problems and fixes the safe ones, pairs your low and high poly meshes for baking, and exports one FBX per asset with presets for Unreal, Substance Painter and Marmoset Toolbag.

Made by Aunmar at [OnMars3D](https://onmars3d.com). Built with Claude.

![A blue classic coupe in the Blender viewport with green lines around its windows and door and a green headlight and blinker, next to the Asset Prep panel with a list of scene issues](docs/images/scene-prep.jpg)

*Check Scene on my classic coupe. The open issue is hard edges without a UV seam. Those edges light up in green, and the headlight has so many that it looks solid.*

## Requirements

- Blender 4.2 or newer (tested on 4.2, 4.5, 5.2 and 5.3)

## Install

1. Download the latest zip from the Releases page.
2. In Blender go to Edit > Preferences > Get Extensions, open the menu at the top right and choose Install from Disk.
3. Pick the zip. The panels show up in the 3D Viewport sidebar (N) under the OM3D tab: Scene Prep, Bake Prep and Batch Export.

## Naming convention

Bake Prep and Batch Export work from object names, so the add-on uses one convention throughout:

```
SM_<Asset>_<Part>_low
SM_<Asset>_<Part>_high
SM_<Asset>_<Part>_high_<Tag>     (extra highs for the same low, e.g. _high_Bolts)
SM_<Asset>_<Part>_low_LOD1       (LODs for Unreal: _LOD1, _LOD2 and so on)
```

`<Part>` is optional, so a one-piece prop can be `SM_Crate_low`. The prefix, separator and suffixes can be changed in the add-on preferences. Unreal collision meshes (`UCX_`, `UBX_`, `USP_`, `UCP_`) follow Unreal's own rule and are left alone.

The rename tools only write plain letters and numbers, which every engine accepts. Accents come off: `Kühlschrank` becomes `Kuhlschrank`, `Größe` becomes `Grosse`. A name in another script, like `Дверь`, becomes a part number (Part01, Part02...).

## Scene Prep

Finds the problems that usually turn up in imported or inherited scenes and lists them in the panel. Pick a scope (Selected, Visible or All) and click Check Scene. All includes hidden objects, except the shapes a rig draws its controls with. Nothing changes in Check mode.

Dense meshes take a while: on my PC about 15 seconds per million faces, and twice that when they have UVs. The number at the mouse pointer shows how far it is in percent. If you only need one object checked, select it and set the scope to Selected.

What it checks:

- **Transforms:** negative scale, non-uniform scale, unapplied rotation and scale
- **Mesh:** n-gons, non-manifold geometry, flipped normals, collapsed faces, overlapping faces, overlapping verts, T-verts, loose verts and edges
- **UVs:** missing UV map, more than one UV map, overlapping UVs (counted per material), flipped (mirrored) UVs, hard edges without a UV seam. Unreal collision meshes don't need UVs, so they are left out here
- **Names:** names off the convention, import junk names like `pCube3` or `polySurface12`, `.001` duplicates, mesh data names that don't match
- **Hierarchy and materials:** group empties, empty material slots, unused materials

How the list works:

- Errors, warnings and info items have their own icons. Hover an issue for a short explanation, or open the Legend.
- Problem verts light up in green in the viewport (Overlapping UVs also fills its faces while its row is open). Open one issue to see only its highlight. The highlight follows local view and hidden objects.
- Every row has buttons to select the objects or the problem parts, and a refresh icon that re-checks just that issue.
- Live mode re-checks objects a moment after you edit, move or rename them. Ctrl+Z brings the list and the highlight back as they were, and Live goes on from there.
- Issues with a safe automatic fix show a fix button when you open them: apply rotation and scale, triangulate n-gons, remove collapsed faces, merge by distance, recalculate flipped normals, delete loose geometry, rename to convention and more.

**Fix mode** applies a set of fixes in one go. Tick what you want, click Preview to see what would change, then Fix. The whole fix is one undo step. Objects never move in the world, and anything the add-on can't fix safely (shared meshes, linked data, mirrored scale unless you allow it) is skipped and listed. That includes animated objects, objects with constraints, objects with live modifiers whose shape would change (Mirror, Array, a Bevel on a scaled object) and meshes that another object uses in a modifier. Apply the modifier first, then run Fix again. Boolean cutters and Shrinkwrap targets do get their rotation and scale applied, as long as the object that uses them keeps its shape. Parts that ride on the bones of a rig stay on them.

## Bake Prep

**Name Pairs** names an unnamed set of lows and highs for you. Pick the collection with the lows, the collection with the highs and an asset name. Each high is matched to the low its surface sits on, so the old names don't have to match. Preview Names lists every rename first, then Rename Pairs does it as one undo step. Lows get `SM_<Asset>_<Part>_low` (meaningful old names are kept as the part, generic ones like `Cylinder.015` become Part01, Part02...), the main high gets `_high`, and extra pieces like screws get a tag from their old name. A one-piece prop that is already called `SM_<Asset>_low` keeps that name. So do Unreal collision meshes and LODs (`_LOD1` and up), which aren't part of a bake; they are listed at the end. Matches that sit close to two lows are marked as worth a look.

![A gray revolver with blue low poly wires over it, next to the Name Pairs panel, which lists each new name with the old name under it](docs/images/name-pairs.jpg)

*Preview Names on a copy of my revolver with messy names. All 17 highs found their low, even the ones called Cylinder.033 and Cube.007.*

**Find Pairs** reads the names and shows:

- each low with its highs (one low can have several highs)
- lows with no high, highs with no low, and meshes not named for baking, each with a select button
- per pair checks: the low has UVs, the low has no overlapping UVs (unless you mark them as stacked on purpose), the high covers the low, and rotation and scale match

![A revolver split into its parts, with blue low poly wires over the gray high poly surfaces, next to the Bake Prep panel with eight pairs and the Explode settings](docs/images/bake-prep.png)

*My revolver after Find Pairs and Explode, with the lows as blue wires over the gray highs. The Core pair is flagged because its low has overlapping UVs.*

Also in the panel:

- **Explode** spreads the pairs out along X, Y or Z so their bakes can't bleed into each other. Boolean cutters and mirror objects that only one pair uses move along with it. Reset puts everything back exactly where it was. A pair stays where it is when one of its objects has constraints, is animated, is a library override or has a scale of 0, or when its cutter also cuts something else. Explode tells you which one. A mirror object that several pairs share stays behind. So does a high that is hidden or not selected when the scope leaves it out: Explode names it, and Find Pairs lists it as a problem until you press Reset.
- **Make Bake Groups** puts each pair in its own collection, named for its Marmoset bake group. Your own collections stay as they are. With Move Into Groups on, the objects leave them, except where another scene or a collection instance shows the same collection.
- **Export for Baking** writes a low and a high FBX per asset for Marmoset Toolbag or Substance Painter, with an option to triangulate the low. Extra highs are joined into one `_high` mesh in the bake file so name matching always finds them. Only complete pairs go into the files. A low without a high, a high without a low and a mesh that isn't named for baking are listed as skipped.

## Batch Export

Exports one FBX per asset into `<folder>/<Asset>/`, grouped by the `<Asset>` part of the name or by collection.

![A textured revolver, a film camera and a scope on a dark studio floor, next to the Batch Export panel with a dry run that lists three FBX files and one skipped object](docs/images/batch-export.jpg)

*Dry Run on three props. It lists one FBX for each with its mesh and triangle counts, and says why the floor is skipped.*

| Preset | Axes | Files |
| --- | --- | --- |
| Unreal | -Y forward, Z up | `SM_<Asset>.fbx` with `_low` dropped from mesh names, `UCX_` collision included, `_LOD1` objects in `SM_<Asset>_LOD1.fbx` |
| Substance | Y forward, Z up | `SM_<Asset>_low.fbx` and `SM_<Asset>_high.fbx`, triangulated |
| Marmoset | Y forward, Z up | `SM_<Asset>_low.fbx` and `SM_<Asset>_high.fbx`, triangulated |

- Every preset setting can be edited in the panel and is saved in the add-on preferences. Reset Preset puts the defaults back.
- Group By Collection names the file after the collection. `Crate` and `SM_Crate` both give `Crate/SM_Crate.fbx`. The meshes in it can have any name. One with `high`, `hi`, `hp` or `highpoly` as a word in its name counts as a high, so the Unreal preset leaves it out and lists it.
- Each asset is moved to the world origin (bottom center by default) for the export only.
- Dry Run lists every file with mesh and triangle counts, the objects it skipped and why, and any Scene Prep warnings for the exported objects. A real export also writes `om3d_export_log.txt`.
- Your scene is never changed. The export works on temporary copies with modifiers applied and deletes them afterwards.

## Reset

Scene Prep and Bake Prep have a Reset link at the top right that clears their lists without touching the scene. Batch Export has a Clear link above its results. Opening a file also starts all three panels empty, which is handy when you record a tutorial.

## Scripting

Every button is a regular Blender operator (`om3d.scene_prep_check`, `om3d.scene_prep_fix`, `om3d.bake_pair`, `om3d.bake_name_apply`, `om3d.export_batch` and so on), so the tools work from the UI, from Python scripts, or from an AI assistant over MCP.

## Known limitations

- Name Pairs matches by position. When two lows are nested inside each other a high can sit almost equally close to both. Those matches are flagged so you can check them.
- Overlapping UVs and overlapping faces are the slowest checks. Live mode skips them on meshes over 5000 faces and keeps the last result. Use the refresh icon to re-check.
- On meshes over 50,000 faces Live only follows scale, rotation, names and materials. The mesh issues stay as they were, and a line in the panel tells you to run Check Scene again.
- Batch Export only writes meshes. Curves, text and collection instances are listed as skipped until you convert them. Instances from Geometry Nodes or particles are not in the file either, and you get a warning when an object has them.
- Explode and Reset work in Edit Mode too, but Blender's Ctrl+Z doesn't take them back there. Press Reset after Explode instead.
- FBX is the only export format for now.

## About this tool

I built this for my own workflow and I'm sharing it as a starting point. Use it, change it, make it yours. It's provided as is, so test it on a copy of your scene first.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
