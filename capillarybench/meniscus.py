"""Read local candidate menisci directly between adjacent original detector rows."""
import numpy as np

from .colour import luminance_from_frame
from .cover import share
from .spatial import image_points, read_polygon
from .values import InputError, integer, rounded, value_range


def edge_minimum(params):
    return value_range(params.get("edge_minimum", .07), "Minimum measured dark step", .01, .9)


def runs(indices):
    """Return inclusive native segments, preserving a break at every unobserved position."""
    if not len(indices):
        return []
    split = np.flatnonzero(np.diff(indices) > 1) + 1
    return [(int(group[0]), int(group[-1])) for group in np.split(indices, split)]


def upper_pair_data(frame, params):
    vertices, region = read_polygon(params.get("points"), frame.shape)
    light, native = luminance_from_frame(frame)
    region_measured = region & native
    measured = np.zeros(frame.shape, dtype=bool)
    measured[:-1] = region_measured[:-1] & region_measured[1:]
    dark_step = np.zeros(frame.shape)
    dark_step[:-1] = light[:-1]-light[1:]
    return vertices, region, measured, dark_step


def meniscus_ledger(frame, params):
    vertices, _, measured, dark_step = upper_pair_data(frame, params)
    cutoff = edge_minimum(params)
    minimum = integer(params.get("minimum_edge_columns", 5), "Minimum edge columns", 2, 1000)
    falling = measured & (dark_step >= cutoff)
    kept = np.zeros(frame.shape, dtype=bool)
    items = []
    for row in np.flatnonzero(falling.any(axis=1)):
        columns = np.flatnonzero(falling[row])
        for left, right in runs(columns):
            width = right-left+1
            if width < minimum:
                continue
            kept[row, left:right+1] = True
            anchor = (left+right)//2
            values = dark_step[row, left:right+1]
            items.append({
                "edge": len(items)+1,
                "upper_row": int(row), "lower_row": int(row+1),
                "first_original_column": left, "last_original_column": right,
                "anchor_xy": [anchor, int(row)],
                "original_paired_columns": width,
                "mean_dark_step": rounded(values.mean(), 6),
                "dark_step_sum": rounded(values.sum(), 8),
                "original_column_steps": [rounded(v, 8) for v in values],
                "grid": list(frame.shape), "scale_mm": frame.metadata.mm_per_pixel,
                "edge_minimum": cutoff,
            })
    default = max(items, key=lambda row: row["original_paired_columns"], default=None)
    return {
        "title": "Meniscus ledger", "annotation": vertices.tolist(),
        "statistics": {
            "original_pair_positions": int(measured.sum()), "reported_edges": len(items),
            "longest_original_edge_columns": default["original_paired_columns"] if default else None,
        },
        "edges": items, "guidance": default,
        "legend": "Lists local original-row dark transitions inside the marked tube window.",
    }, {"main": np.where(measured, dark_step, np.nan), "support": measured, "selection": kept}


def liquid_profile(frame, params):
    h, w = frame.shape
    markers = image_points(params.get("points") or [[w//2, 0], [w//2, h-1]],
                           frame.shape, "Tube axis profile", 2, 2)
    endpoints = np.clip(np.rint(markers).astype(int), [0, 0], [w-1, h-1])
    column = int(endpoints[0, 0])
    if column != endpoints[1, 0]:
        raise InputError("Use two locations on the same original detector column.")
    start, end = sorted(int(y) for y in endpoints[:, 1])
    light, valid = luminance_from_frame(frame)
    marked = np.zeros(frame.shape, dtype=bool)
    marked[start:end+1, column] = True
    observed = marked & valid
    row_values = list(range(start, end+1))
    step = np.zeros(frame.shape, dtype=bool)
    for row in row_values[:-1]:
        if observed[row, column] and observed[row+1, column]:
            step[row, column] = light[row, column]-light[row+1, column] >= edge_minimum(params)
    return {
        "title": "Original liquid column profile",
        "annotation": [[column, start], [column, end]],
        "statistics": {"original_readings": int(observed.sum()), "downward_dark_steps": int(step.sum()),
                       "original_coverage": share(observed.sum(), marked.sum())},
        "profile": {"original_row": row_values, "luminance": [rounded(light[y, column], 6)
                        if observed[y, column] else None for y in row_values]},
        "legend": "Reads direct light along one original tube column.",
    }, {"main": np.where(observed, light, np.nan), "support": observed, "selection": step, "path": marked}


def liquid_cells(frame, params):
    vertices, area = read_polygon(params.get("points"), frame.shape)
    light, native = luminance_from_frame(frame)
    measured = area & native
    ceiling = value_range(params.get("liquid_maximum", .26), "Liquid shade upper limit", .01, .9)
    shaded = measured & (light <= ceiling)
    step = integer(params.get("cell_px", 16), "Original panel cell size", 3, 100)
    cells = []
    for y in range(0, frame.shape[0], step):
        for x in range(0, frame.shape[1], step):
            block = np.s_[y:y+step, x:x+step]
            observed = int(measured[block].sum())
            dark = int(shaded[block].sum())
            if observed:
                cells.append({"original_left": x, "original_top": y, "measured_pixels": observed,
                              "shaded_pixels": dark, "shaded_fraction": share(dark, observed)})
    return {
        "title": "Tube-window light cells", "annotation": vertices.tolist(),
        "statistics": {"reported_cells": len(cells), "original_pixels": int(measured.sum()),
                       "shaded_pixels": int(shaded.sum())},
        "cells": cells, "legend": "Reports darker liquid-side image support in fixed original detector cells.",
    }, {"main": np.where(measured, light, np.nan), "support": measured, "selection": shaded}
