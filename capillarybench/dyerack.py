"""Dye reference tube rack ledger, equal-volume mix planning and same-grid repeat review.

The rack holds capillary tubes of one common inner diameter.  For every tube the
analyst marks three pieces of photo evidence:

* a meniscus window, inside which the liquid surface is read from adjacent
  original detector rows using their downward dark step (the lower of the two
  paired rows is the reported surface row);
* the volumetric (fill-to) line row;
* a submerged colour-reading point.

A same-optical-path grey-code calibration strip maps measured linear light to
concentration fractions.  Only tubes whose meniscus actually reaches the
volumetric line are eligible for the equal-volume mixer; the others stay in
their rack position.  Evidence that is missing or unreadable asks for a
retake instead of being guessed.
"""

from fractions import Fraction
from math import gcd

import numpy as np

from .colour import luminance_from_frame
from .meniscus import runs
from .spatial import rectangle
from .values import InputError, integer, mapping, rounded, sequence, text_value, value_range


# ---------------------------------------------------------------------------
# Small validated value helpers
# ---------------------------------------------------------------------------

def _fraction(value, label):
    """Accept '3/8', '0.25' or '1' and return an exact Fraction in [0, 1]."""
    if isinstance(value, bool):
        raise InputError(f"{label} must be a concentration fraction.")
    if isinstance(value, int):
        result = Fraction(value)
    elif isinstance(value, float):
        result = Fraction(value).limit_denominator(10_000_000)
    elif isinstance(value, str):
        text = text_value(value, label, 40)
        try:
            if "/" in text:
                numerator, denominator = text.split("/", 1)
                result = Fraction(int(numerator.strip()), int(denominator.strip()))
            else:
                result = Fraction(text)
        except (ValueError, ZeroDivisionError) as exc:
            raise InputError(f"{label} must be a fraction such as 3/8 or 0.25.") from exc
    else:
        raise InputError(f"{label} must be a concentration fraction.")
    if result < 0 or result > 1:
        raise InputError(f"{label} must lie between 0 and 1 inclusive.")
    return result


def fraction_text(value):
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def _tube_label(entry, index):
    label = entry.get("tube") or f"T{index + 1}"
    return text_value(label, "Tube label", 24)


def _window_slice(entry, shape):
    corners = sequence(entry.get("window"), "Tube meniscus window", 2, 2)
    row_slice, column_slice = rectangle(corners, shape)
    if (row_slice.stop - row_slice.start) < 3 or (column_slice.stop - column_slice.start) < 3:
        raise InputError("Each tube meniscus window must cover at least 3 × 3 pixels.")
    return row_slice, column_slice


def _point(entry, shape, name):
    coords = sequence(entry.get(name), name, 2, 2)
    col = integer(coords[0], f"{name} column", 0, shape[1] - 1)
    row = integer(coords[1], f"{name} row", 0, shape[0] - 1)
    return col, row


# ---------------------------------------------------------------------------
# Same-optical-path grey-code concentration calibration
# ---------------------------------------------------------------------------

def _normalise_grey(value):
    number = value_range(value, "Calibration grey code", 0, 255)
    if number > 1.0:
        number /= 255.0
    return rounded(number, 6)


def calibration_curve(params):
    """Return (grey_light, concentration) arrays, sorted by measured light."""
    raw = sequence(params.get("calibration"), "Grey-code calibration entries", 2, 24)
    entries = []
    for item in raw:
        block = mapping(item, "Calibration entry")
        light = _normalise_grey(block.get("grey"))
        concentration = _fraction(block.get("concentration"), "Calibration concentration")
        entries.append((light, concentration))
    lights = np.array([light for light, _ in entries], dtype=float)
    if np.unique(lights).size != lights.size:
        raise InputError("Calibration grey codes must be distinct.")
    order = np.argsort(lights)
    return lights[order], [entries[pos][1] for pos in order]


def concentration_at_light(light, lights, concentrations, snap_concentration=0.03):
    """Piecewise-linear interpolation of concentration against measured light.

    Readings whose interpolated concentration lies within
    ``snap_concentration`` of a grey-code anchor return that anchor's exact
    fraction, so detector noise does not turn a 1/2 reference into a long odd
    fraction.  Outside the measured grey-code range no concentration is guessed.
    """
    if light < lights[0] - 1e-9 or light > lights[-1] + 1e-9:
        return None
    position = int(np.searchsorted(lights, light, side="right"))
    if position == 0:
        return Fraction(concentrations[0])
    if position >= len(lights):
        return Fraction(concentrations[-1])
    span = lights[position] - lights[position - 1]
    weight = 0.0 if span <= 0 else (light - lights[position - 1]) / span
    lower = Fraction(concentrations[position - 1])
    upper = Fraction(concentrations[position])
    interpolated = lower + (upper - lower) * Fraction(float(weight)).limit_denominator(1_000_000)
    anchors = (Fraction(concentrations[position - 1]), Fraction(concentrations[position]))
    nearest = min(anchors, key=lambda anchor: abs(anchor - interpolated))
    if abs(nearest - interpolated) <= snap_concentration:
        return nearest
    return interpolated


# ---------------------------------------------------------------------------
# Per-tube photo evidence
# ---------------------------------------------------------------------------

def _meniscus_choice(light, valid, row_slice, column_slice, cutoff):
    """Find adjacent original-row dark steps; report the widest, lowest one."""
    measured = np.zeros(light.shape, dtype=bool)
    region = np.zeros(light.shape, dtype=bool)
    region[row_slice, column_slice] = True
    measured[:-1] = region[:-1] & region[1:] & valid[:-1] & valid[1:]
    step = np.zeros(light.shape)
    step[:-1] = light[:-1] - light[1:]
    falling = measured & (step >= cutoff)
    edges = []
    for row in np.flatnonzero(falling.any(axis=1)):
        for left, right in runs(np.flatnonzero(falling[row])):
            values = step[row, left:right + 1]
            edges.append({
                "upper_row": int(row), "lower_row": int(row + 1),
                "first_original_column": int(left), "last_original_column": int(right),
                "paired_columns": int(right - left + 1),
                "mean_dark_step": rounded(float(values.mean()), 6),
                "dark_step_sum": rounded(float(values.sum()), 8),
            })
    if not edges:
        return None, edges, measured
    # The surface is the lowest qualifying dark row; among edges on that row
    # the widest transition (then the strongest dark step) identifies the tube
    # meniscus rather than a narrow glass artefact.
    lowest = max(edge["lower_row"] for edge in edges)
    on_row = [edge for edge in edges if edge["lower_row"] == lowest]
    chosen = max(on_row, key=lambda edge: (edge["paired_columns"], edge["dark_step_sum"]))
    return chosen, edges, measured


def _read_colour_point(frame, light, entry, radius):
    col, row = _point(entry, frame.shape, "colour_point")
    height, width = frame.shape
    rows = slice(max(0, row - radius), min(height, row + radius + 1))
    cols = slice(max(0, col - radius), min(width, col + radius + 1))
    yy, xx = np.ogrid[rows.start:rows.stop, cols.start:cols.stop]
    disk = (yy - row) ** 2 + (xx - col) ** 2 <= radius ** 2
    good = disk & frame.valid[rows, cols]
    requested = int(disk.sum())
    observed = int(good.sum())
    coverage = observed / requested if requested else 0.0
    values = light[rows, cols][good]
    median = rounded(float(np.median(values)), 6) if observed else None
    rgb = frame.rgb[row, col].tolist() if frame.valid[row, col] else None
    return {
        "colour_xy": [col, row], "aperture_radius": radius, "requested_pixels": requested,
        "observed_pixels": observed, "support_coverage": rounded(coverage, 5),
        "median_linear_light": median, "centre_rgb": rgb,
    }


def evaluate_tubes(frame, params):
    """Measure every annotated tube and return tube records plus overlay planes."""
    entries = sequence(params.get("tubes"), "Annotated tubes", 1, 40)
    cutoff = value_range(params.get("edge_minimum", 0.07), "Minimum measured dark step", 0.01, 0.9)
    tolerance = integer(params.get("line_tolerance_rows", 1), "Volumetric line row tolerance", 0, 12)
    radius = integer(params.get("colour_radius_px", 3), "Colour reading radius", 0, 30)
    lights, concentrations = calibration_curve(params)
    snap_concentration = value_range(
        params.get("calibration_snap", 0.03), "Calibration snap concentration", 0.0, 0.5
    )
    light, valid = luminance_from_frame(frame)

    shape = frame.shape
    support = np.zeros(shape, dtype=bool)
    eligible_mask = np.zeros(shape, dtype=bool)
    uncertain_mask = np.zeros(shape, dtype=bool)
    path_mask = np.zeros(shape, dtype=bool)
    labels = set()
    records = []
    missing_points = []
    for index, raw in enumerate(entries):
        entry = mapping(raw, "Tube annotation")
        label = _tube_label(entry, index)
        if label in labels:
            raise InputError(f"Tube label {label} is repeated.")
        labels.add(label)
        # Persist the original annotation geometry so findings can be reopened
        # and re-measured on an independent same-grid repeat photo.
        record = {
            "tube": label, "sealed_sample": bool(entry.get("sealed_sample", False)),
            "window": [list(map(int, corner)) for corner in entry["window"]],
        }
        row_slice, column_slice = _window_slice(entry, shape)
        support[row_slice, column_slice] = True
        chosen, edges, measured = _meniscus_choice(
            light, valid, row_slice, column_slice, cutoff
        )
        support |= measured
        problems = []
        try:
            fill_col, fill_row = _point(entry, shape, "fill_line")
            record["fill_line"] = [fill_col, fill_row]
            record["fill_line_xy"] = [fill_col, fill_row]
            path_mask[fill_row, column_slice] = True
        except InputError:
            fill_row = None
            problems.append("missing_fill_line")
            missing_points.append({"tube": label, "missing": "fill_line"})
        try:
            colour_col, colour_row = _point(entry, shape, "colour_point")
            record["colour_point"] = [colour_col, colour_row]
        except InputError:
            problems.append("missing_colour_point")
            missing_points.append({"tube": label, "missing": "colour_point"})
        colour = None
        if "colour_point" in record:
            colour = _read_colour_point(frame, light, entry, radius)
            record["colour_reading"] = colour

        if chosen is None:
            problems.append("meniscus_not_observed")
        else:
            record["meniscus"] = chosen
            record["candidate_edges"] = edges
            lower = chosen["lower_row"]
            path_mask[lower, chosen["first_original_column"]:chosen["last_original_column"] + 1] = True
            if fill_row is None:
                problems.append("fill_line_unchecked")
            else:
                gap = abs(lower - fill_row)
                record["meniscus_fill_row_gap"] = gap
                if gap <= tolerance:
                    record["at_volumetric_line"] = True
                else:
                    record["at_volumetric_line"] = False
                    problems.append("off_volumetric_line")

        if colour is not None:
            if colour["support_coverage"] < 0.66 or not colour["observed_pixels"]:
                problems.append("colour_unreadable")
            else:
                fraction = concentration_at_light(
                    colour["median_linear_light"], lights, concentrations, snap_concentration
                )
                if fraction is None:
                    problems.append("colour_outside_calibration")
                else:
                    record["measured_light"] = colour["median_linear_light"]
                    record["concentration_fraction"] = fraction_text(fraction)
                    record["concentration_value"] = float(fraction)
        if "concentration_fraction" not in record:
            if "colour_unreadable" not in problems and "missing_colour_point" not in problems:
                problems.append("colour_unreadable")

        record["needs_retake"] = bool(problems)
        record["evidence_issues"] = problems
        eligible = (
            not record["needs_retake"]
            and record.get("at_volumetric_line", False)
            and "concentration_fraction" in record
        )
        record["mixer_eligible"] = bool(eligible)
        if eligible:
            eligible_mask[row_slice, column_slice] = True
        else:
            uncertain_mask[row_slice, column_slice] = True
        records.append(record)

    return records, missing_points, {
        "main": np.where(support, light, np.nan), "support": support,
        "selection": eligible_mask, "uncertain": uncertain_mask, "path": path_mask,
    }


def dye_rack_ledger(frame, params):
    records, missing_points, arrays = evaluate_tubes(frame, params)
    eligible = [row["tube"] for row in records if row["mixer_eligible"]]
    retakes = [row["tube"] for row in records if row["needs_retake"]]
    sealed = [row["tube"] for row in records if row["sealed_sample"]]
    lights, concentrations = calibration_curve(params)
    calibration_input = [
        {"grey": rounded(float(light), 6), "concentration": fraction_text(conc)}
        for light, conc in zip(lights, concentrations)
    ]
    report = {
        "title": "Dye reference rack ledger",
        "annotation": [row.get("fill_line_xy") for row in records if row.get("fill_line_xy")],
        "grid": list(frame.shape), "scale_mm": frame.metadata.mm_per_pixel,
        "edge_minimum": value_range(params.get("edge_minimum", 0.07), "Minimum measured dark step", 0.01, 0.9),
        "line_tolerance_rows": integer(params.get("line_tolerance_rows", 1), "Volumetric line row tolerance", 0, 12),
        "colour_radius_px": integer(params.get("colour_radius_px", 3), "Colour reading radius", 0, 30),
        "calibration_snap": value_range(params.get("calibration_snap", 0.03), "Calibration snap concentration", 0.0, 0.5),
        "calibration_input": calibration_input,
        "statistics": {
            "annotated_tubes": len(records), "mixer_eligible_tubes": len(eligible),
            "retake_requested_tubes": len(retakes), "sealed_sample_tubes": len(sealed),
        },
        "tubes": records,
        "missing_read_points": missing_points,
        "calibration": calibration_input,
        "legend": (
            "Menisci use adjacent original-row dark steps, reporting the lower row; only tubes "
            "actually reaching their volumetric line are mixer eligible. Unreadable evidence asks for a retake."
        ),
    }
    return report, arrays


# ---------------------------------------------------------------------------
# Equal-volume mixer planning
# ---------------------------------------------------------------------------

def _ledger_from_params(params):
    if isinstance(params.get("rack_ledger"), dict):
        return params["rack_ledger"]
    guide = params.get("ledger_finding")
    if isinstance(guide, dict) and isinstance(guide.get("tubes"), list):
        return guide
    raise InputError("Choose a saved dye reference rack ledger before planning a work order.")


def _planning_tubes(ledger):
    tubes = []
    for row in ledger["tubes"]:
        if not row.get("mixer_eligible"):
            continue
        tubes.append({
            "tube": row["tube"],
            "concentration": _fraction(row["concentration_fraction"], f"Tube {row['tube']} concentration"),
            "sealed": bool(row.get("sealed_sample", False)),
        })
    return tubes


def _targets(params, eligible):
    raw = sequence(params.get("targets"), "Requested finished tubes", 1, len(eligible) or 1)
    by_label = {row["tube"]: index for index, row in enumerate(eligible)}
    targets = []
    seen = set()
    for item in raw:
        block = mapping(item, "Finished tube request")
        label = text_value(block.get("tube"), "Finished tube label", 24)
        if label not in by_label:
            raise InputError(f"Finished tube {label} is not a mixer-eligible tube in the saved ledger.")
        if label in seen:
            raise InputError(f"Finished tube {label} is requested more than once.")
        seen.add(label)
        targets.append({"index": by_label[label], "tube": label,
                        "concentration": _fraction(block.get("concentration"), f"Target for {label}")})
    return targets


def plan_mixes(params):
    ledger = _ledger_from_params(params)
    max_mixes = integer(params.get("max_mixes", 6), "Available mixer operations", 1, 24)
    eligible = _planning_tubes(ledger)
    if len(eligible) < 2:
        raise InputError("At least two volumetric-line, readable tubes are needed for the mixer.")
    targets = _targets(params, eligible)
    target_indexes = [item["index"] for item in targets]
    goal = {item["index"]: item["concentration"] for item in targets}
    start = tuple(row["concentration"] for row in eligible)
    sealed = tuple(row["sealed"] for row in eligible)

    def reached(state):
        return all(state[index] == goal[index] for index in target_indexes)

    if reached(start):
        return [], 0, eligible, targets

    node_budget = integer(params.get("search_node_budget", 60_000), "Search node budget", 1000, 5_000_000)

    def lcm(values):
        result = 1
        for value in values:
            result = result * value.denominator // gcd(result, value.denominator)
        return int(result)

    base_lcm = lcm(start)

    def reachable_prune(state, mixes_left):
        """Pairwise averaging is a convex, dyadic operation.

        With every initial concentration expressible over a common denominator
        L, after k pair-averagings every value is an integer multiple of
        1 / (L·2**k), and every value stays inside the current [min, max]
        envelope.  A target outside either bound cannot be reached.
        """
        low, high = min(state), max(state)
        unit_denominator = base_lcm * (2 ** mixes_left)
        for index in target_indexes:
            target = goal[index]
            if state[index] == target:
                continue
            if target < low or target > high:
                return True
            if unit_denominator % target.denominator != 0:
                return True
        return False

    def search(allow_sealed, depth_limit):
        nodes = 0
        best = [None]
        # Pareto frontier of (remaining depth, sealed opened) already explored
        # per concrete state.  A revisit is dominated when a prior visit had at
        # least as many mixes left and opened no more sealed samples.
        memo = {}

        def dominated(state, remaining, opened):
            frontier = memo.setdefault(state, [])
            for prior_remaining, prior_opened in frontier:
                if prior_remaining >= remaining and prior_opened <= opened:
                    return True
            frontier.append((remaining, opened))
            return False

        def dfs(state, depth, path, sealed_opened):
            nonlocal nodes
            nodes += 1
            if nodes > node_budget:
                raise InputError("The mix search exceeded its node budget; narrow the request or add mixer operations.")
            if reached(state):
                best[0] = (list(path), sealed_opened)
                return True
            if depth == depth_limit:
                return False
            mixes_left = depth_limit - depth
            if reachable_prune(state, mixes_left):
                return False
            if dominated(state, mixes_left, sealed_opened):
                return False
            # A product that has already reached its target is finished: later
            # operations must not touch it, so every product is at target when
            # the round ends (simultaneous completion without re-opening one).
            settled = {index for index in target_indexes if state[index] == goal[index]}
            pending = [index for index in target_indexes if index not in settled]
            count = len(state)
            candidates = []
            for i in range(count):
                if i in settled:
                    continue
                for j in range(i + 1, count):
                    if j in settled or state[i] == state[j]:
                        continue
                    if not allow_sealed and (sealed[i] or sealed[j]):
                        continue
                    averaged = (state[i] + state[j]) / 2
                    # Prefer moves that pull a pending product toward its target.
                    score = 0
                    for index in pending:
                        if index in (i, j):
                            score += abs(state[index] - goal[index]) - abs(averaged - goal[index])
                    candidates.append((score, i, j, averaged))
            candidates.sort(key=lambda item: item[0], reverse=True)
            for _score, i, j, averaged in candidates:
                updated = list(state)
                updated[i] = updated[j] = averaged
                opened = sealed_opened + int(sealed[i]) + int(sealed[j])
                path.append((i, j))
                if dfs(tuple(updated), depth + 1, path, opened):
                    return True
                path.pop()
            return False

        dfs(start, 0, [], 0)
        return best[0]

    def greedy(allow_sealed):
        """Deterministic constructive pass: repeatedly apply the legal pair that
        most reduces a pending product's distance to its target.  Provides a
        fast feasible upper bound on the number of mixer operations."""
        state = list(start)
        path = []
        opened = 0
        for _ in range(max_mixes):
            if reached(tuple(state)):
                return path, opened
            settled = {index for index in target_indexes if state[index] == goal[index]}
            pending = [index for index in target_indexes if index not in settled]
            best_move = None
            best_score = None
            count = len(state)
            for i in range(count):
                if i in settled:
                    continue
                for j in range(i + 1, count):
                    if j in settled or state[i] == state[j]:
                        continue
                    if not allow_sealed and (sealed[i] or sealed[j]):
                        continue
                    averaged = (state[i] + state[j]) / 2
                    score = 0.0
                    for index in pending:
                        if index in (i, j):
                            score += float(abs(state[index] - goal[index]) - abs(averaged - goal[index]))
                    opens = int(sealed[i]) + int(sealed[j])
                    ranking = (score, -opens)
                    if best_score is None or ranking > best_score:
                        best_score = ranking
                        best_move = (i, j, averaged, opens)
            if best_move is None:
                return None
            i, j, averaged, opens = best_move
            state[i] = state[j] = averaged
            opened += opens
            path.append((i, j))
        return (path, opened) if reached(tuple(state)) else None

    # Prefer a plan that never breaks a sealed sample.  A fast greedy pass gives
    # a feasible operation ceiling; one bounded DFS at that ceiling seeks an
    # equally short order that opens no more sealed samples, then falls back to
    # the greedy order if exhaustive refinement is too large.
    solution = None
    for allow_sealed in (False, True):
        upper = greedy(allow_sealed)
        if upper is None:
            continue
        ceiling = len(upper[0])
        try:
            candidate = search(allow_sealed, ceiling)
        except InputError:
            candidate = None
        solution = candidate or upper
        if solution is not None:
            break
    if solution is None:
        return None, max_mixes, eligible, targets
    path, sealed_opened = solution
    return path, sealed_opened, eligible, targets


def _overlay_for_plan(frame, ledger, path, eligible):
    shape = frame.shape
    support = np.zeros(shape, dtype=bool)
    selection = np.zeros(shape, dtype=bool)
    path_mask = np.zeros(shape, dtype=bool)
    involved = set()
    for i, j in path:
        involved.add(eligible[i]["tube"])
        involved.add(eligible[j]["tube"])
    for row in ledger["tubes"]:
        # Window geometry is stored on the saved finding via tube records' meniscus columns.
        meniscus = row.get("meniscus")
        if not meniscus:
            continue
        left, right = meniscus["first_original_column"], meniscus["last_original_column"]
        lower = meniscus["lower_row"]
        band = slice(max(0, lower - 12), min(shape[0], lower + 18))
        cols = slice(max(0, left - 2), min(shape[1], right + 3))
        support[band, cols] = True
        if row["tube"] in involved:
            selection[band, cols] = True
        path_mask[lower, left:right + 1] = True
    light, _ = luminance_from_frame(frame)
    return {"main": np.where(support, light, np.nan), "support": support,
            "selection": selection, "path": path_mask}


def dye_mix_plan(frame, params):
    path, sealed_opened, eligible, targets = plan_mixes(params)
    ledger = _ledger_from_params(params)
    start = {row["tube"]: fraction_text(row["concentration"]) for row in eligible}
    if path is None:
        report = {
            "title": "Dye mixer work order",
            "statistics": {"work_order_issued": 0, "requested_mixes": None,
                           "eligible_tubes": len(eligible), "sealed_samples_opened": None},
            "decision": {
                "feasible": False,
                "reason": "No sequence within the available mixer operations makes every requested tube "
                          "reach its target at the same final operation. No work order is issued.",
            },
            "starting_concentrations": [{"tube": label, "concentration": value} for label, value in start.items()],
            "targets": [{"tube": item["tube"], "concentration": fraction_text(item["concentration"])} for item in targets],
            "legend": "The mixer combines whole equal-volume tube pairs and splits the blend back equally; no external liquid is used.",
        }
        blank = np.zeros(frame.shape, dtype=bool)
        light, _ = luminance_from_frame(frame)
        return report, {"main": np.where(blank, light, np.nan), "support": blank, "selection": blank, "path": blank}

    # Replay the plan with exact fractions to build a directly operable order.
    state = {row["tube"]: row["concentration"] for row in eligible}
    sealed_labels = {row["tube"] for row in eligible if row["sealed"]}
    steps = []
    opened = set()
    for order, (i, j) in enumerate(path, start=1):
        a, b = eligible[i]["tube"], eligible[j]["tube"]
        before_a, before_b = state[a], state[b]
        blended = (before_a + before_b) / 2
        state[a] = state[b] = blended
        # A sealed sample's original seal is valid for one opening only; the
        # first operation on it breaks the seal and it can never be reused.
        breaks_a = a in sealed_labels and a not in opened
        breaks_b = b in sealed_labels and b not in opened
        already_a = a in sealed_labels and a in opened
        already_b = b in sealed_labels and b in opened
        for label in (a, b):
            if label in sealed_labels:
                opened.add(label)
        steps.append({
            "order": order, "tube_a": a, "tube_b": b,
            "concentration_a_before": fraction_text(before_a),
            "concentration_b_before": fraction_text(before_b),
            "blended_concentration": fraction_text(blended),
            "breaks_original_seal_a": breaks_a, "breaks_original_seal_b": breaks_b,
            "seal_already_broken_a": already_a, "seal_already_broken_b": already_b,
        })
    final = [{"tube": label, "concentration": fraction_text(value)} for label, value in state.items()]
    target_labels = {item["tube"] for item in targets}
    retained_sealed = sorted(sealed_labels - opened)
    report = {
        "title": "Dye mixer work order",
        "statistics": {
            "work_order_issued": 1, "requested_mixes": len(path),
            "eligible_tubes": len(eligible), "sealed_samples_opened": len(opened),
            "sealed_samples_retained": len(retained_sealed),
        },
        "decision": {"feasible": True,
                     "reason": "Every requested tube reaches its target concentration at the common final operation."},
        "starting_concentrations": [{"tube": label, "concentration": value} for label, value in start.items()],
        "targets": [{"tube": item["tube"], "concentration": fraction_text(item["concentration"])} for item in targets],
        "work_order": steps,
        "final_concentrations": final,
        "opened_sealed_samples": sorted(opened),
        "retained_sealed_samples": retained_sealed,
        "untouched_tubes": sorted(label for label in state if label not in target_labels and label not in {s for step in steps for s in (step["tube_a"], step["tube_b"])}),
        "legend": "Combine the whole contents of the two listed tubes, blend fully, then split equally back into the same two tubes. No external liquid.",
    }
    return report, _overlay_for_plan(frame, ledger, path, eligible)


# ---------------------------------------------------------------------------
# Independent same-grid repeat review
# ---------------------------------------------------------------------------

def _saved_plan(params):
    plan = params.get("plan_finding")
    if isinstance(plan, dict) and isinstance(plan.get("work_order"), list):
        return plan
    return None


def dye_rack_repeat(frame, params):
    ledger = _ledger_from_params(params)
    saved_grid = ledger.get("grid")
    if saved_grid is not None and saved_grid != list(frame.shape):
        raise InputError("The repeat photo must use the saved detector grid (same height and width).")
    saved_scale = ledger.get("scale_mm")
    if saved_scale is not None and abs(float(saved_scale) / frame.metadata.mm_per_pixel - 1) > 0.005:
        raise InputError("The repeat photo must keep the saved pixel spacing (same optical path and scale).")
    # Re-measure with the exact saved geometry and calibration.
    replay = dict(params)
    replay["tubes"] = [
        {
            "tube": row["tube"], "window": row["window"], "fill_line": row["fill_line"],
            "colour_point": row["colour_point"], "sealed_sample": row.get("sealed_sample", False),
        }
        for row in ledger["tubes"]
    ]
    replay["calibration"] = ledger["calibration_input"]
    # Reuse the exact decision parameters stored with the ledger.
    for saved_key in ("edge_minimum", "line_tolerance_rows", "colour_radius_px", "calibration_snap"):
        if saved_key in ledger:
            replay[saved_key] = ledger[saved_key]
    records, missing_points, arrays = evaluate_tubes(frame, replay)
    by_label = {row["tube"]: row for row in records}
    original = {row["tube"]: row for row in ledger["tubes"]}
    concentration_tolerance = value_range(
        params.get("concentration_tolerance", 0.02), "Target concentration tolerance", 0.0, 0.5
    )

    plan = _saved_plan(params)
    target_lookup = {}
    if plan:
        for item in plan.get("targets", []):
            target_lookup[item["tube"]] = _fraction(item["concentration"], "Saved target concentration")
    product_labels = sorted(target_lookup)
    sealed_labels = [row["tube"] for row in ledger["tubes"] if row.get("sealed_sample")]
    opened_sealed = set(plan.get("opened_sealed_samples", [])) if plan else set()
    retained_labels = [label for label in sealed_labels if label not in opened_sealed]

    product_checks = []
    retained_checks = []
    observed_errors = []

    for label in product_labels:
        current = by_label.get(label)
        target = target_lookup[label]
        check = {"tube": label, "target_concentration": fraction_text(target)}
        if current is None or current["needs_retake"]:
            check.update({"at_volumetric_line": False, "concentration_match": False,
                          "status": "incomplete_evidence", "issues": current["evidence_issues"] if current else ["tube_missing"]})
            observed_errors.append({"tube": label, "errors": check["issues"]})
        else:
            line_ok = bool(current.get("at_volumetric_line"))
            measured = _fraction(current["concentration_fraction"], f"Repeat concentration for {label}")
            concentration_ok = abs(float(measured - target)) <= concentration_tolerance
            check.update({
                "at_volumetric_line": line_ok,
                "measured_concentration": current["concentration_fraction"],
                "concentration_match": concentration_ok,
                "meniscus_fill_row_gap": current.get("meniscus_fill_row_gap"),
                "status": "pass" if line_ok and concentration_ok else "fail",
            })
            if not (line_ok and concentration_ok):
                faults = []
                if not line_ok:
                    faults.append("off_volumetric_line")
                if not concentration_ok:
                    faults.append("target_concentration_missed")
                observed_errors.append({"tube": label, "errors": faults})
        product_checks.append(check)

    for label in retained_labels:
        current = by_label.get(label)
        prior = original.get(label, {})
        check = {"tube": label}
        if current is None or current["needs_retake"]:
            check.update({"liquid_level_unchanged": False, "concentration_unchanged": False,
                          "status": "incomplete_evidence", "issues": current["evidence_issues"] if current else ["tube_missing"]})
            observed_errors.append({"tube": label, "errors": check["issues"]})
        else:
            prior_gap = prior.get("meniscus_fill_row_gap")
            level_ok = prior_gap is not None and current.get("meniscus_fill_row_gap") == prior_gap
            prior_conc = _fraction(prior["concentration_fraction"], f"Saved concentration for {label}")
            current_conc = _fraction(current["concentration_fraction"], f"Repeat concentration for {label}")
            conc_ok = abs(float(current_conc - prior_conc)) <= concentration_tolerance
            check.update({
                "liquid_level_unchanged": level_ok, "saved_meniscus_fill_row_gap": prior_gap,
                "repeat_meniscus_fill_row_gap": current.get("meniscus_fill_row_gap"),
                "concentration_unchanged": conc_ok,
                "saved_concentration": prior["concentration_fraction"],
                "measured_concentration": current["concentration_fraction"],
                "status": "pass" if level_ok and conc_ok else "fail",
            })
            if not (level_ok and conc_ok):
                faults = []
                if not level_ok:
                    faults.append("liquid_level_changed")
                if not conc_ok:
                    faults.append("concentration_changed")
                observed_errors.append({"tube": label, "errors": faults})
        retained_checks.append(check)

    # Keep the original meniscus segment revalidation explicitly available.
    meniscus_revalidation = [
        {
            "tube": row["tube"],
            "saved_lower_row": original[row["tube"]].get("meniscus", {}).get("lower_row"),
            "repeat_lower_row": row.get("meniscus", {}).get("lower_row"),
            "repeat_edges": row.get("candidate_edges", []),
            "at_volumetric_line": row.get("at_volumetric_line"),
            "needs_retake": row["needs_retake"],
            "evidence_issues": row["evidence_issues"],
        }
        for row in records
    ]

    fail_mask = np.zeros(frame.shape, dtype=bool)
    for row in records:
        meniscus = row.get("meniscus")
        if not meniscus:
            continue
        if row["needs_retake"] or row["tube"] in {item["tube"] for item in observed_errors}:
            left, right = meniscus["first_original_column"], meniscus["last_original_column"]
            fail_mask[meniscus["lower_row"], left:right + 1] = True

    report = {
        "title": "Dye rack repeat check",
        "statistics": {
            "products_checked": len(product_checks), "retained_samples_checked": len(retained_checks),
            "products_passing": sum(1 for item in product_checks if item.get("status") == "pass"),
            "retained_samples_passing": sum(1 for item in retained_checks if item.get("status") == "pass"),
            "observed_errors": len(observed_errors), "missing_read_points": len(missing_points),
        },
        "product_checks": product_checks,
        "retained_sample_checks": retained_checks,
        "observed_errors": observed_errors,
        "missing_read_points": missing_points,
        "meniscus_revalidation": meniscus_revalidation,
        "legend": "Independent same-grid repeat photo: products are checked at the volumetric line and target concentration; retained sealed samples must keep their own level and concentration.",
    }
    arrays["warm"] = fail_mask
    return report, arrays
