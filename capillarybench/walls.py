"""Measure glass silhouette width and originally observed wall positions."""
import numpy as np
from scipy.ndimage import binary_erosion, find_objects, label

from .colour import luminance_from_frame
from .cover import share, summaries
from .meniscus import runs
from .spatial import read_polygon
from .values import integer, rounded, value_range


def glass_limit(params):
    return value_range(params.get("glass_maximum", .23), "Dark glass silhouette threshold", .01, .93)


def wall_ledger(frame, params):
    vertices, area = read_polygon(params.get("points"), frame.shape)
    light, native = luminance_from_frame(frame)
    measured = area & native
    cutoff = glass_limit(params)
    dark = measured & (light <= cutoff)
    labels, total = label(dark)
    width_floor = integer(params.get("minimum_wall_width", 5), "Minimum glass silhouette width", 2, 1000)
    height_floor = integer(params.get("minimum_wall_rows", 4), "Minimum measured wall rows", 2, 1000)
    entries = []
    marked = np.zeros(frame.shape, dtype=bool)
    for identity, bounds in enumerate(find_objects(labels), start=1):
        ys, xs = bounds
        if ys.stop-ys.start < height_floor or xs.stop-xs.start < width_floor:
            continue
        stations = []
        for y in range(ys.start, ys.stop):
            known_runs = runs(np.flatnonzero(labels[y] == identity))
            widest = max(known_runs, key=lambda pair: pair[1]-pair[0], default=None)
            if widest is None or widest[1]-widest[0]+1 < width_floor:
                continue
            left, right = widest
            stations.append({"original_row": y, "left_xy": [left, y], "right_xy": [right, y],
                             "width_px": right-left+1})
        if len(stations) < height_floor:
            continue
        widths = [mark["width_px"] for mark in stations]
        mid = stations[(len(stations)-1)//2]
        entry = {
            "wall": identity, "stations": stations, "median_width_px": rounded(np.median(widths), 4),
            "width_mm": rounded(np.median(widths)*frame.metadata.mm_per_pixel, 6),
            "anchor_row": mid["original_row"], "left_xy": mid["left_xy"], "right_xy": mid["right_xy"],
            "grid": list(frame.shape), "scale_mm": frame.metadata.mm_per_pixel, "glass_maximum": cutoff,
        }
        entries.append(entry)
        for station in stations:
            y = station["original_row"]
            marked[y, station["left_xy"][0]] = True
            marked[y, station["right_xy"][0]] = True
    guide = max(entries, key=lambda item: len(item["stations"]), default=None)
    return {
        "title": "Capillary wall ledger", "annotation": vertices.tolist(),
        "statistics": {
            "original_pixels": int(measured.sum()), "visible_dark_components": total,
            "reported_walls": len(entries), "guidance_median_width_px": guide["median_width_px"] if guide else None,
        },
        "wall_profiles": entries, "guidance": guide,
        "legend": "Lists each original wall pair with its measured row and width through the glass silhouette.",
    }, {"main": np.where(measured, light, np.nan), "support": measured, "selection": marked}


def tube_shade(frame, params):
    vertices, selected = read_polygon(params.get("points"), frame.shape)
    light, native = luminance_from_frame(frame)
    observed = selected & native
    shaded = observed & (light <= glass_limit(params))
    size = frame.metadata.mm_per_pixel
    return {
        "title": "Observed tube silhouette area", "annotation": vertices.tolist(),
        "statistics": {
            "measured_original_pixels": int(observed.sum()), "shaded_original_pixels": int(shaded.sum()),
            "shaded_area_mm2": rounded(shaded.sum()*size**2, 6), "original_coverage": share(observed.sum(), selected.sum()),
        },
        "legend": "Measures apparent glass silhouette area on the detector plane.",
    }, {"main": np.where(observed, light, np.nan), "support": observed, "selection": shaded}


def glass_defects(frame, params):
    vertices, area = read_polygon(params.get("points"), frame.shape)
    inside = binary_erosion(area, iterations=integer(params.get("rim_px", 2), "Exclude outer support", 1, 20))
    light, native = luminance_from_frame(frame)
    observed = inside & native
    ceiling = value_range(params.get("shadow_maximum", .11), "Optical inclusions darkness", .01, .9)
    defects = observed & (light <= ceiling)
    minimum = integer(params.get("minimum_pixels", 4), "Minimum inclusion pixels", 1, 30000)
    labels, count = label(defects)
    pieces = summaries(labels, light, frame.metadata.mm_per_pixel, minimum, 70)
    keep = np.isin(labels, [item["patch"] for item in pieces])
    return {
        "title": "Visible glass inclusions", "annotation": vertices.tolist(),
        "statistics": {"original_body_pixels": int(observed.sum()), "dark_regions": count,
                       "reported_inclusions": len(pieces), "reported_dark_pixels": int(keep.sum())},
        "inclusions": pieces, "legend": "Maps local dark regions visible within the sample boundary.",
    }, {"main": np.where(observed, light, np.nan), "support": observed, "selection": keep}
