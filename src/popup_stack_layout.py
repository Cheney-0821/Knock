"""DPI-scaled Win32 popup slot geometry (no Windows imports; unit-testable).

All rectangles here use the caller's coordinate space (Win32 work area, often
physical pixels under a DPI-aware process). The notification image includes its
transparent shadow margins; edge margins apply to the visible card rectangle.
"""

MIN_POPUP_SCALE = 0.75
MAX_POPUP_SCALE = 1.35

VALID_POSITIONS = ("左上", "顶部", "右上", "左下", "底部", "右下", "自定义")
VALID_STACK_MODES = ("stack", "list")
VALID_ENTER_ANIMATIONS = ("slide", "fade", "pop")
VALID_SLIDE_DIRECTIONS = ("auto", "top", "bottom", "left", "right")


def _clamp(value, lower, upper):
    return max(lower, min(value, max(lower, upper)))


def clamp_popup_scale(value, default=1.0):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v:  # NaN
        return default
    return round(max(MIN_POPUP_SCALE, min(MAX_POPUP_SCALE, v)), 2)


def normalize_custom_anchor(anchor):
    if not isinstance(anchor, dict):
        return None
    try:
        rel_x = float(anchor.get("rel_x"))
        rel_y = float(anchor.get("rel_y"))
    except (TypeError, ValueError):
        return None
    if rel_x != rel_x or rel_y != rel_y:
        return None
    monitor = anchor.get("monitor")
    if not isinstance(monitor, str):
        monitor = ""
    return {
        "monitor": monitor.strip()[:64],
        "rel_x": round(max(0.0, min(1.0, rel_x)), 4),
        "rel_y": round(max(0.0, min(1.0, rel_y)), 4),
    }


def _clamp_canvas_or_card(x, y, win_w, win_h, card_rect, work_rect, *, card_only=False):
    left, top, right, bottom = work_rect
    if card_only and card_rect is not None:
        cx, cy, cw, ch = card_rect
        return (
            _clamp(x, left - cx, right - cx - cw),
            _clamp(y, top - cy, bottom - cy - ch),
        )
    return (
        _clamp(x, left, right - win_w),
        _clamp(y, top, bottom - win_h),
    )


def anchor_position(position, win_w, win_h, card_rect, work_rect, scale,
                    *, side_margin=56, top_margin=64, custom_anchor=None):
    left, top, right, bottom = work_rect
    cx, cy, cw, ch = card_rect
    sx = max(1, round(side_margin * scale))
    sy = max(1, round(top_margin * scale))

    if position == "自定义":
        norm = normalize_custom_anchor(custom_anchor)
        if norm is not None:
            span_x = max(0, (right - left) - cw)
            span_y = max(0, (bottom - top) - ch)
            card_x = left + round(norm["rel_x"] * span_x)
            card_y = top + round(norm["rel_y"] * span_y)
            return _clamp_canvas_or_card(
                card_x - cx, card_y - cy, win_w, win_h, card_rect, work_rect, card_only=True
            )
        # Fallback to top-right when custom_anchor is missing/invalid.
        position = "右上"

    if position == "顶部":
        card_x = left + ((right - left) - cw) // 2
        card_y = top + sy
        return _clamp_canvas_or_card(
            card_x - cx, card_y - cy, win_w, win_h, card_rect, work_rect, card_only=True
        )

    if position == "底部":
        card_x = left + ((right - left) - cw) // 2
        card_y = bottom - sy - ch
        return _clamp_canvas_or_card(
            card_x - cx, card_y - cy, win_w, win_h, card_rect, work_rect, card_only=True
        )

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


def _infer_card_box(base_x, base_y, card_rect, image_size):
    if card_rect is not None:
        cx, cy, cw, ch = card_rect
        return base_x + cx, base_y + cy, cw, ch
    return base_x, base_y, image_size[0], image_size[1]


def slot_position(base_x, base_y, depth, position, scale,
                  *, gap_x=12, gap_y=12, work_rect, image_size,
                  card_rect=None, stack_mode="stack", list_gap=10):
    """Compute target canvas (x, y) for slot depth 0..2.

    - stack_mode == 'stack': staggered overlap (depth 0 front, 1..2 inward behind).
    - stack_mode == 'list': macOS-style vertical tile list with zero card overlap.
    """
    depth = max(0, min(int(depth), 2))
    left, top, right, bottom = work_rect
    width, height = image_size
    card_x, card_y, cw, ch = _infer_card_box(base_x, base_y, card_rect, image_size)
    center_x = card_x + cw / 2.0
    center_y = card_y + ch / 2.0
    mid_x = (left + right) / 2.0
    mid_y = (top + bottom) / 2.0

    # Determine vertical expansion direction (top half -> down, bottom half -> up)
    if position in ("左上", "顶部", "右上"):
        expand_down = True
    elif position in ("左下", "底部", "右下"):
        expand_down = False
    else:
        expand_down = center_y <= mid_y

    if stack_mode == "list":
        step_y = ch + max(1, round(list_gap * scale))
        x = base_x
        y = base_y + step_y * depth if expand_down else base_y - step_y * depth
        card_only = position in ("顶部", "底部", "自定义") or card_rect is not None
        return _clamp_canvas_or_card(x, y, width, height, card_rect, work_rect, card_only=card_only)

    # Staggered stack mode
    dx_mag = max(1, round(gap_x * scale)) * depth
    dy_mag = max(1, round(gap_y * scale)) * depth

    if position in ("顶部", "底部"):
        x = base_x
    elif "右" in position:
        x = base_x - dx_mag
    elif "左" in position:
        x = base_x + dx_mag
    else:
        # Custom anchor: stagger inward toward horizontal center
        x = base_x - dx_mag if center_x >= mid_x else base_x + dx_mag

    y = base_y + dy_mag if expand_down else base_y - dy_mag
    card_only = position in ("顶部", "底部", "自定义")
    return _clamp_canvas_or_card(x, y, width, height, card_rect, work_rect, card_only=card_only)


def resolve_slide_direction(position, slide_direction, base_x, base_y,
                            card_rect, work_rect):
    """Resolve 'auto' into one of 'left' | 'right' | 'top' | 'bottom'."""
    if slide_direction in ("top", "bottom", "left", "right"):
        return slide_direction
    if position == "顶部":
        return "top"
    if position == "底部":
        return "bottom"
    if "右" in position:
        return "right"
    if "左" in position:
        return "left"

    # Custom position: pick the nearest edge of the monitor work area.
    left, top, right, bottom = work_rect
    cx, cy, cw, ch = card_rect
    card_l = base_x + cx
    card_t = base_y + cy
    card_r = card_l + cw
    card_b = card_t + ch
    dists = {
        "left": max(0, card_l - left),
        "right": max(0, right - card_r),
        "top": max(0, card_t - top),
        "bottom": max(0, bottom - card_b),
    }
    return min(dists, key=dists.get)


def slide_start_xy(final_x, final_y, direction, win_w, win_h,
                   card_rect, work_rect, scale, *, offscreen_gap=60):
    """Return (start_x, start_y, fade_with_slide) for slide entrance.

    When the notification sits near the chosen screen edge, slides cleanly from
    just off-screen. When anchored far from that edge (e.g. center of screen or
    opposite corner), uses a crisp short-travel offset paired with fade-in so
    cards never fly across the whole monitor.
    """
    left, top, right, bottom = work_rect
    cx, cy, cw, ch = card_rect
    gap = max(1, round(offscreen_gap * scale))
    short_travel = max(1, round(72 * scale))
    near_x_limit = max(round(260 * scale), round(cw * 1.15))
    near_y_limit = max(round(220 * scale), round(ch * 2.2))

    card_l = final_x + cx
    card_t = final_y + cy
    card_r = card_l + cw
    card_b = card_t + ch

    if direction == "right":
        if (right - card_r) <= near_x_limit:
            return right + gap, final_y, False
        return final_x + short_travel, final_y, True

    if direction == "left":
        if (card_l - left) <= near_x_limit:
            return left - win_w - gap, final_y, False
        return final_x - short_travel, final_y, True

    if direction == "top":
        if (card_t - top) <= near_y_limit:
            return final_x, top - win_h - gap, False
        return final_x, final_y - short_travel, True

    # direction == "bottom"
    if (bottom - card_b) <= near_y_limit:
        return final_x, bottom + gap, False
    return final_x, final_y + short_travel, True
