"""Repeat actual native detector measurements at archived tube coordinates."""
import numpy as np
from scipy.ndimage import binary_erosion, label

from .colour import luminance_from_frame
from .cover import share, summaries
from .meniscus import edge_minimum, upper_pair_data
from .spatial import read_polygon
from .values import InputError, integer, mapping, rounded, sequence, value_range
from .walls import glass_limit


def validate_guide(frame, payload, label_text):
    guide = mapping(payload, label_text)
    h, w = frame.shape
    spacing = value_range(guide.get("scale_mm"), "Saved pixel spacing", .001, 10)
    if guide.get("grid") != [h, w] or abs(spacing/frame.metadata.mm_per_pixel-1) > .005:
        raise InputError("The current photo must use the saved detector grid and pixel spacing.")
    return guide


def saved_meniscus_region(frame, params):
    guide = validate_guide(frame, params["meniscus_finding"], "Saved original meniscus")
    h, w = frame.shape
    row = integer(guide.get("upper_row"), "Saved upper source row", 0, h-2)
    left = integer(guide.get("first_original_column"), "Saved left source column", 0, w-1)
    right = integer(guide.get("last_original_column"), "Saved right source column", left, w-1)
    region = np.zeros(frame.shape, dtype=bool)
    region[row:row+2, left:right+1] = True
    vertices = np.asarray([[left, row], [right, row], [right, row+1], [left, row+1]])
    return vertices, region, edge_minimum(guide)


def meniscus_repeat(frame, params):
    if "meniscus_finding" in params:
        vertices, region, cutoff = saved_meniscus_region(frame, params)
    else:
        vertices, region = read_polygon(params.get("points"), frame.shape)
        cutoff = edge_minimum(params)
    light, valid = luminance_from_frame(frame)
    requested = np.zeros(frame.shape, dtype=bool)
    measured = np.zeros(frame.shape, dtype=bool)
    steps = np.zeros(frame.shape)
    requested[:-1] = region[:-1] & region[1:]
    measured[:-1] = requested[:-1] & valid[:-1] & valid[1:]
    steps[:-1] = light[:-1]-light[1:]
    dark = measured & (steps >= cutoff)
    total, original, falling = int(requested.sum()), int(measured.sum()), int(dark.sum())
    anchors = [
        {
            "original_column": int(column),
            "upper_row": int(row), "lower_row": int(row+1),
            "upper_observed": bool(valid[row, column]),
            "lower_observed": bool(valid[row+1, column]),
            "measured_dark_step": rounded(steps[row, column], 8) if measured[row, column] else None,
            "status": ("confirmed" if dark[row, column] else "unconfirmed") if measured[row, column] else "missing_evidence",
        }
        for row, column in (divmod(index, frame.shape[1]) for index in np.flatnonzero(requested))
    ]
    confirmed = sum(item["status"] == "confirmed" for item in anchors)
    unconfirmed = sum(item["status"] == "unconfirmed" for item in anchors)
    missing = sum(item["status"] == "missing_evidence" for item in anchors)
    return {
        "title": "Meniscus repeat check", "annotation": vertices.tolist(),
        "statistics": {
            "expected_original_pairs": total, "measured_original_pairs": original,
            "falling_original_pairs": falling, "original_pair_coverage": share(original, total),
            "falling_pair_fraction": share(falling, original),
            "confirmed_anchors": confirmed, "unconfirmed_anchors": unconfirmed,
            "missing_evidence_anchors": missing,
        },
        "anchors": anchors,
        "legend": "Re-reads the upper and lower original image at every saved edge column. Confirmed anchors keep the archived strong dark step; measured but weaker anchors are unconfirmed; any unobserved image marks missing evidence.",
    }, {"main": np.where(measured, steps, np.nan), "support": measured, "selection": dark,
        "uncertain": measured & ~dark, "missing": requested & ~measured}


def saved_wall_region(frame, params):
    guide = validate_guide(frame, params["wall_finding"], "Saved original wall pair")
    h, w = frame.shape
    region = np.zeros(frame.shape, dtype=bool)
    points = []
    for raw in sequence(guide.get("stations"), "Saved wall stations", 1, h):
        row = mapping(raw, "Saved wall station")
        ordinate = integer(row.get("original_row"), "Wall source row", 0, h-1)
        x1, y1 = sequence(row.get("left_xy"), "Saved left wall point", 2, 2)
        x2, y2 = sequence(row.get("right_xy"), "Saved right wall point", 2, 2)
        left = integer(x1, "Left wall source column", 0, w-1)
        right = integer(x2, "Right wall source column", left, w-1)
        if y1 != ordinate or y2 != ordinate:
            raise InputError("Saved wall positions must use the same original row.")
        region[ordinate, [left, right]] = True
        points.append((ordinate, left, right))
    return region, points, glass_limit(guide)


def wall_repeat(frame, params):
    light, valid = luminance_from_frame(frame)
    if "wall_finding" in params:
        requested, positions, cutoff = saved_wall_region(frame, params)
        lo, hi = positions[0], positions[-1]
        vertices = [[lo[1], lo[0]], [lo[2], lo[0]], [hi[2], hi[0]], [hi[1], hi[0]]]
    else:
        polygon, requested = read_polygon(params.get("points"), frame.shape)
        positions, vertices = [], polygon.tolist()
        cutoff = glass_limit(params)
    measured = requested & valid
    dark = measured & (light <= cutoff)
    stations = [{
        "original_row": row, "left_point_observed": bool(measured[row, left]),
        "right_point_observed": bool(measured[row, right]),
        "left_wall_dark": bool(dark[row, left]), "right_wall_dark": bool(dark[row, right]),
    } for row, left, right in positions]
    return {
        "title": "Wall repeat check", "annotation": vertices,
        "statistics": {
            "expected_original_points": int(requested.sum()), "observed_original_points": int(measured.sum()),
            "dark_wall_points": int(dark.sum()), "original_coverage": share(measured.sum(), requested.sum()),
        },
        "stations": stations, "legend": "Checks present original evidence at the stored wall locations.",
    }, {"main": np.where(measured, light, np.nan), "support": measured, "selection": dark,
        "uncertain": requested & ~measured}


def paired_menisci(first, second, params):
    if second.shape != first.shape or abs(second.metadata.mm_per_pixel/first.metadata.mm_per_pixel-1) > .005:
        raise InputError("Use captures already aligned on the same original detector grid.")
    vertices, area, first_original, first_steps = upper_pair_data(first, params)
    _, _, second_original, second_steps = upper_pair_data(second, params)
    joint = first_original & second_original
    floor = edge_minimum(params)
    prior = joint & (first_steps >= floor)
    current = joint & (second_steps >= floor)
    return {
        "title": "Paired meniscus transition", "annotation": vertices.tolist(),
        "statistics": {"shared_measured_pairs": int(joint.sum()), "transitions_in_both": int((prior & current).sum()),
                       "lost_transitions": int((prior & ~current).sum()), "new_transitions": int((current & ~prior).sum())},
        "legend": "Compares dark transitions on the two captures' jointly measured same-coordinate pairs.",
    }, {"main": np.where(joint, second_steps-first_steps, np.nan), "support": joint, "selection": prior ^ current,
        "uncertain": area & ~joint}


def empty_glass_reference(frame, params):
    vertices, area = read_polygon(params.get("points"), frame.shape)
    light, native = luminance_from_frame(frame)
    measured = area & native
    bright_floor = value_range(params.get("clear_minimum", .40), "Minimum clear glass light", .01, .96)
    clear = measured & (light >= bright_floor)
    values = light[clear]
    return {
        "title": "Clear-tube reference light", "annotation": vertices.tolist(),
        "statistics": {
            "measured_original_pixels": int(measured.sum()), "clear_original_pixels": len(values),
            "median_clear_light": rounded(np.median(values), 6) if len(values) else None,
            "clear_lower_decile": rounded(np.quantile(values, .1), 6) if len(values) else None,
        },
        "legend": "Reads original lighting where the clear glass reference reaches the selected level.",
    }, {"main": np.where(measured, light, np.nan), "support": measured, "selection": clear}


def rack_border(frame, params):
    vertices, area = read_polygon(params.get("points"), frame.shape)
    light, native = luminance_from_frame(frame)
    radius = integer(params.get("rim_px", 3), "Rack strip width", 1, 20)
    border = area & ~binary_erosion(area, iterations=radius)
    measured = border & native
    dark = measured & (light <= glass_limit(params))
    rows = [{"original_row": int(y), "marked_pixels": int(border[y].sum()),
             "observed_pixels": int(measured[y].sum()), "dark_pixels": int(dark[y].sum())}
            for y in np.flatnonzero(border.any(axis=1))]
    return {
        "title": "Original rack edge shadow", "annotation": vertices.tolist(),
        "statistics": {"expected_edge_pixels": int(border.sum()), "observed_edge_pixels": int(measured.sum()),
                       "dark_edge_pixels": int(dark.sum())},
        "rows": rows, "legend": "Separates faint edges around the marked rack border from unmeasured source pixels.",
    }, {"main": np.where(measured, light, np.nan), "support": measured, "selection": dark,
        "uncertain": border & ~native}


def bright_inclusions(frame, params):
    vertices, area = read_polygon(params.get("points"), frame.shape)
    light, native = luminance_from_frame(frame)
    measured = area & native
    cutoff = value_range(params.get("clear_minimum", .45), "Minimum apparent bubble light", .03, .98)
    bright = measured & (light >= cutoff)
    labels, total = label(bright)
    minimum = integer(params.get("minimum_pixels", 6), "Minimum observed bright area", 1, 10000)
    bubbles = summaries(labels, light, frame.metadata.mm_per_pixel, minimum, 75)
    chosen = np.isin(labels, [part["patch"] for part in bubbles])
    return {
        "title": "Bright inclusions in liquid", "annotation": vertices.tolist(),
        "statistics": {"original_liquid_window_pixels": int(measured.sum()), "bright_components": total,
                       "reported_bright_inclusions": len(bubbles), "bright_inclusion_pixels": int(chosen.sum())},
        "inclusions": bubbles, "legend": "Measures visible bright cues inside a chosen liquid-side detector region.",
    }, {"main": np.where(measured, light, np.nan), "support": measured, "selection": chosen}
