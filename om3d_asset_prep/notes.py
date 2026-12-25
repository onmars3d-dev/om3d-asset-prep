# SPDX-License-Identifier: GPL-3.0-or-later
"""Texts in the sidebar that can need more than one line. Blender cuts a text short when it is
wider than its place. How much room there is was measured in photos of Blender 4.2 to 5.3 with a
Resolution Scale of 1 to 2.

Blender translates a text that it knows, like "Names", to the language of the interface. It
doesn't get to do that with the parts of a text, as half of it would be in another language."""
import blf


def lines(text, fits):
    """*text* split between words into lines. fits: tells if a line is short enough. A word that
    is too long gets a line of its own."""
    out = []
    for word in text.split(" "):
        if out and fits(f"{out[-1]} {word}"):
            out[-1] += " " + word
        else:
            out.append(word)
    return out


def _screen(context):
    """The Resolution Scale, how many pixels wide a line is, how wide the sidebar is, and a
    function that measures a text."""
    system = context.preferences.system
    scale = system.ui_scale or 1.0      # 0 in a Blender without a window
    region = context.region
    if region and not context.region_popup:
        # region.width isn't enough, as Ctrl+MMB zooms what is in the sidebar
        view = region.view2d.region_to_view
        sidebar = view(region.width - 1, 0)[0] - view(0, 0)[0]
    else:       # a popup with the panel has as much room as a sidebar that is this wide
        sidebar = 250 * scale
    blf.size(0, context.preferences.ui_styles[0].widget.points * scale)
    return scale, system.pixel_size or 1, sidebar, lambda text: blf.dimensions(0, text)[0]


def note(context, layout, text, icon="NONE", boxes=0, buttons=0):
    """A label over as many lines as it needs. Spaces in front of the text are there on every
    line. boxes: how many boxes the layout is in. buttons: how many icon buttons are next to it."""
    scale, _line, sidebar, width = _screen(context)
    # what is left of the sidebar next to its margins and tabs, the icon and the buttons
    room = sidebar - scale * (62 + 26 * (icon != "NONE") + 18 * buttons + 10 * boxes)
    words = text.lstrip(" ")
    indent = " " * (len(text) - len(words))
    parts = lines(words, lambda t: width(indent + t) <= room)
    col = layout.column(align=True)
    for i, part in enumerate(parts):
        col.label(text=indent + part, icon="BLANK1" if i and icon != "NONE" else icon,
                  translate=len(parts) == 1)


def checkbox(context, layout, data, name):
    """A checkbox with its text over as many lines as it needs. The layout is in a box and has
    use_property_split, which puts the checkbox in the right 60%."""
    scale, _line, sidebar, width = _screen(context)
    room = 0.6 * (sidebar - 72 * scale) - 26 * scale
    first, *rest = lines(data.bl_rna.properties[name].name, lambda t: width(t) <= room)
    layout.prop(data, name, text=first, translate=not rest)
    for part in rest:
        row = layout.split(factor=0.4, align=True)
        row.use_property_split = False
        row.label()
        row = row.row()
        row.alignment = "LEFT"      # below the text, not below the box to tick
        # the setting once more, so a click on this line ticks the box too
        row.prop(data, name, text=part, emboss=False, toggle=True, translate=False)


def button_lines(context, text, others):
    """The lines *text* needs on a button with an icon that shares a row in a box with other
    things. others: how wide those are, in widget units."""
    scale, line, sidebar, width = _screen(context)
    unit = 18 * scale + 2 * line
    room = sidebar - 58 * scale - 5 * line

    def fits(part):
        # when a row is too wide, Blender makes everything in it narrower by the same factor
        button = width(part) + 1.75 * unit
        return button * min(1, room / (button + others * unit)) >= width(part) + 23 * scale
    return lines(text, fits)


def side_by_side(context, name, text):
    """Tells if *name*, with an icon, and *text* have room in one row of a box, between two icon
    buttons."""
    scale, line, sidebar, width = _screen(context)
    unit = 18 * scale + 2 * line        # each button takes one, and the icon and the gaps take two
    return width(name) + width(text) + 4 * unit <= sidebar - 58 * scale - 5 * line
