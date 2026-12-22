"""DPI-scaled Win32 popup slot geometry (no Windows imports; unit-testable).

All rectangles here use the caller's coordinate space (Win32 work area, often
physical pixels under a DPI-aware process). The notification image includes its
transparent shadow margins; edge margins apply to the visible card rectangle.
"""


def _clamp(value, lower, upper):
    return max(lower, min(value, max(lower, upper)))


def anchor_position(position, win_w, win_h, card_rect, work_rect, scale,
                    *, side_margin=56, top_margin=64):
    left, top, right, bottom = work_rect
    cx, cy, cw, ch = card_rect
    sx = max(1, round(side_margin * scale))
    sy = max(1, round(top_margin * scale))

    if "右" in position:
        x = right - sx - (cx + cw)
    else:
        x = left + sx - cx
    if "下" in position:
        y = bottom - sy - (cy + ch)
    else:
        y = top + sy - cy

    return (_clamp(x, left, right - win_w),
            _clamp(y, top, bottom - win_h))


def slot_position(base_x, base_y, depth, position, scale,
                  *, gap_x=12, gap_y=12, work_rect, image_size):
    """depth 0: newest/front; depth 1..2: progressively behind/inward."""
    depth = max(0, min(int(depth), 2))
    dx = max(1, round(gap_x * scale)) * depth
    dy = max(1, round(gap_y * scale)) * depth
    x = base_x - dx if "右" in position else base_x + dx
    y = base_y + dy if "上" in position else base_y - dy
    left, top, right, bottom = work_rect
    width, height = image_size
    return (_clamp(x, left, right - width),
            _clamp(y, top, bottom - height))
