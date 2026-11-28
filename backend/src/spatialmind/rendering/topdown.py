"""Labelled top-down floor-plan render (PNG) of the spatial memory.

This is the image Agent 4 shows the VLM for semantic verification when no Blender render is
available. It is deliberately plain and high-contrast: north up, every object outlined and
labelled with its id, an arrow for the direction its front faces, doors orange, windows blue.
"""

from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont

from spatialmind.geometry.boxes import footprint, front_vector, opening_segment
from spatialmind.memory import SpatialMemory
from spatialmind.schemas import OpeningKind

PX_PER_M = 120
MARGIN = 70

_COLORS: dict[str, tuple[int, int, int]] = {
    "bed": (129, 140, 248),
    "nightstand": (192, 132, 252),
    "desk": (52, 211, 153),
    "chair": (251, 191, 36),
    "wardrobe": (167, 139, 250),
    "dresser": (244, 114, 182),
    "bookshelf": (45, 212, 191),
    "sofa": (56, 189, 248),
    "armchair": (2, 132, 199),
    "coffee_table": (245, 158, 11),
    "tv_stand": (251, 113, 133),
    "filing_cabinet": (148, 163, 184),
    "table_lamp": (250, 204, 21),
}


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.load_default(size=size)
    except (TypeError, OSError):  # Pillow without FreeType
        return ImageFont.load_default()


def _overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    pad = 4
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def render_topdown_png(memory: SpatialMemory) -> bytes:
    room = memory.room
    width = int(room.width * PX_PER_M) + 2 * MARGIN
    height = int(room.depth * PX_PER_M) + 2 * MARGIN
    img = Image.new("RGB", (width, height), (250, 250, 248))
    draw = ImageDraw.Draw(img)
    label_font, small_font, title_font = _font(15), _font(12), _font(18)

    def px(x: float, y: float) -> tuple[float, float]:
        return (MARGIN + x * PX_PER_M, MARGIN + (room.depth - y) * PX_PER_M)

    # room + 1 m grid
    draw.rectangle([px(0, room.depth), px(room.width, 0)], fill=(255, 255, 255))
    for i in range(1, int(room.width) + 1):
        draw.line([px(i, 0), px(i, room.depth)], fill=(230, 230, 230))
    for j in range(1, int(room.depth) + 1):
        draw.line([px(0, j), px(room.width, j)], fill=(230, 230, 230))
    draw.rectangle([px(0, room.depth), px(room.width, 0)], outline=(40, 40, 40), width=5)
    draw.text((width / 2, MARGIN / 2 - 8), "NORTH", fill=(60, 60, 60), font=title_font, anchor="mm")
    draw.text(
        (width / 2, height - MARGIN / 2 + 8),
        "SOUTH",
        fill=(60, 60, 60),
        font=title_font,
        anchor="mm",
    )
    draw.text((MARGIN / 2 - 6, height / 2), "W", fill=(60, 60, 60), font=title_font, anchor="mm")
    draw.text(
        (width - MARGIN / 2 + 6, height / 2), "E", fill=(60, 60, 60), font=title_font, anchor="mm"
    )

    for op in room.openings:
        seg = opening_segment(room, op)
        color = (245, 140, 20) if op.kind == OpeningKind.DOOR else (30, 144, 255)
        draw.line([px(seg.min_x, seg.min_y), px(seg.max_x, seg.max_y)], fill=color, width=9)

    # Shapes first: floor furniture as boxes with a front arrow, items resting on furniture
    # (lamps) as circles on top. Labels are drawn last so nothing covers them.
    floor = [o for o in memory.objects.values() if o.supported_by is None]
    resting = [o for o in memory.objects.values() if o.supported_by is not None]
    for obj in floor:
        box = footprint(obj)
        color = _COLORS.get(obj.category, (160, 160, 160))
        fill = tuple(int(c * 0.35 + 255 * 0.65) for c in color)
        draw.rectangle(
            [px(box.min_x, box.max_y), px(box.max_x, box.min_y)],
            fill=(fill[0], fill[1], fill[2]),
            outline=color,
            width=3,
        )
        cx, cy = px(obj.x, obj.y)
        fx, fy = front_vector(obj.rotation)
        half = (box.width if fx else box.depth) / 2 * PX_PER_M
        tip = (cx + fx * (half - 6), cy - fy * (half - 6))
        draw.line([(cx, cy), tip], fill=(30, 30, 30), width=2)
        ox, oy = -fy * 6, -fx * 6  # arrow head
        back = (tip[0] - fx * 10, tip[1] + fy * 10)
        draw.polygon(
            [tip, (back[0] + ox, back[1] + oy), (back[0] - ox, back[1] - oy)], fill=(30, 30, 30)
        )
    for obj in resting:
        box = footprint(obj)
        color = _COLORS.get(obj.category, (160, 160, 160))
        draw.ellipse(
            [px(box.min_x, box.max_y), px(box.max_x, box.min_y)],
            fill=color,
            outline=(60, 60, 60),
            width=2,
        )

    room_cx, room_cy = px(room.width / 2, room.depth / 2)
    placed: list[tuple[float, float, float, float]] = []  # label boxes already drawn
    for obj in floor:
        box = footprint(obj)
        lines = [obj.id] + [f"+ {o.id}" for o in resting if o.supported_by == obj.id]
        cx, cy = px(obj.x, obj.y)
        w_px, h_px = box.width * PX_PER_M, box.depth * PX_PER_M
        if min(w_px, h_px) < 80:  # too small to hold its label: put it just outside, inwards
            dx, dy = room_cx - cx, room_cy - cy
            if abs(dx) * h_px >= abs(dy) * w_px:
                cx += (w_px / 2 + 8) * (1 if dx >= 0 else -1)
                anchor = "lm" if dx >= 0 else "rm"
            else:
                cy += (h_px / 2 + 8 + 8 * len(lines)) * (1 if dy >= 0 else -1)
                anchor = "mm"
        else:
            cy -= 12
            anchor = "mm"
        text = "\n".join(lines)
        font = label_font if len(lines) == 1 else small_font
        step = 1 if cy <= room_cy else -1  # nudge labels towards the room centre
        for _ in range(8):  # keep labels of neighbouring objects from overlapping
            bbox = draw.multiline_textbbox((cx, cy), text, font=font, anchor=anchor, align="center")
            if not any(_overlap(bbox, other) for other in placed):
                break
            cy += step * (bbox[3] - bbox[1] + 6)
        placed.append(bbox)
        draw.rectangle([bbox[0] - 3, bbox[1] - 2, bbox[2] + 3, bbox[3] + 2], fill=(255, 255, 255))
        draw.multiline_text(
            (cx, cy), text, fill=(15, 15, 15), font=font, anchor=anchor, align="center"
        )

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
