"""Procedural dye reference tube rack images for an end-to-end mixing exercise.

The scene contains eight equal-inner-diameter vertical capillaries over a
transmitted-light plate, a same-optical-path grey-code calibration strip, two
sealed retained samples from a different batch and one tube whose meniscus sits
below its volumetric line.  A second frame is an independent same-grid repeat
photo used by the repeat check.
"""

from datetime import datetime, timedelta, timezone

import numpy as np

from .colour import srgb_to_linear
from .frame import Frame, Scene


DYE_SOURCE = "capillarybench-dye-rack-v1"
DYE_LABEL = "D-12 · Synthetic dye reference rack"
WIDTH, HEIGHT = 560, 300

# Tube centre columns and the common volumetric (fill-to) row.
CENTRES = (48, 108, 168, 228, 288, 348, 408, 468)
HALF_WIDTH = 20
FILL_ROW = 168
TOP_ROW = 58
# Meniscus lower rows: tube 3 is intentionally short of the volumetric line.
MENISCUS_ROWS = (168, 168, 184, 168, 168, 168, 168, 168)
# Concentrations as dyadic fractions so equal-volume averaging stays exact.
CONCENTRATIONS = (0.0, 0.25, 0.5, 0.5, 0.75, 1.0, 0.125, 0.625)
SEALED = (False, False, False, False, False, False, True, True)
# Grey-code calibration strip measured-light levels and their concentration fractions.
# The light levels mirror the liquid formula liquid_light = 0.82 - 0.66 * concentration.
CAL_LIGHTS = (0.835, 0.7375, 0.655, 0.49, 0.4075, 0.325, 0.15)
CAL_CONCENTRATIONS = (0.0, 0.125, 0.25, 0.5, 0.625, 0.75, 1.0)
CAL_Y = 26
CAL_LEFT, CAL_PATCH_WIDTH = 232, 42


def _encode(light):
    """Inverse of colour.srgb_to_linear, returning an 8-bit display value."""
    value = np.where(light <= 0.0031308, 12.92 * light, 1.055 * np.power(light, 1 / 2.4) - 0.055)
    return int(np.rint(np.clip(value, 0, 1) * 255))


def _tube_window(centre):
    return [[centre - HALF_WIDTH + 2, TOP_ROW - 6], [centre + HALF_WIDTH - 2, FILL_ROW + 30]]


def example_geometry():
    """Return the tube annotations and calibration entries matching the scene."""
    tubes = []
    for index, centre in enumerate(CENTRES):
        tubes.append({
            "tube": f"D{index + 1}",
            "window": _tube_window(centre),
            "fill_line": [centre, FILL_ROW],
            "colour_point": [centre, FILL_ROW + 26],
            "sealed_sample": SEALED[index],
        })
    calibration = [
        {"grey": round(light, 4), "concentration": fraction}
        for light, fraction in zip(CAL_LIGHTS, (fraction_text(c) for c in CAL_CONCENTRATIONS))
    ]
    return tubes, calibration


def fraction_text(value):
    from fractions import Fraction

    result = Fraction(value).limit_denominator(1000)
    return str(result.numerator) if result.denominator == 1 else f"{result.numerator}/{result.denominator}"


def rack_image(repeat=False):
    rng = np.random.default_rng(771 + int(repeat))
    y, x = np.indices((HEIGHT, WIDTH))
    base_light = 0.90
    pixels = np.full((HEIGHT, WIDTH, 3), _encode(base_light), dtype=np.uint8).astype(float)
    plate = (x >= 18) & (x <= 540) & (y >= 40) & (y <= 252)
    pixels[plate] = _encode(0.84)

    # Same-optical-path grey calibration strip.
    for index, light in enumerate(CAL_LIGHTS):
        left = CAL_LEFT + index * CAL_PATCH_WIDTH
        patch = (x >= left) & (x < left + CAL_PATCH_WIDTH - 4) & (y >= CAL_Y - 12) & (y <= CAL_Y + 12)
        shade = _encode(light)
        pixels[patch] = [shade * 0.99, shade, shade * 1.01]

    for index, centre in enumerate(CENTRES):
        concentration = CONCENTRATIONS[index]
        meniscus_row = MENISCUS_ROWS[index]
        inner = np.abs(x - centre) <= (HALF_WIDTH - 3)
        glass = np.abs(x - centre) <= HALF_WIDTH
        column = glass & (y >= TOP_ROW) & (y <= 246)
        # Glass walls are darker silhouettes.
        pixels[column & ~inner] = _encode(0.34)
        # Liquid gets darker as concentration rises, matching the calibration sense.
        liquid_light = 0.82 - 0.66 * concentration
        liquid = inner & (y >= meniscus_row)
        pixels[liquid] = _encode(liquid_light)
        # The meniscus band is the darkest adjacent pair: row meniscus_row-1 -> meniscus_row.
        band = inner & (y == meniscus_row)
        pixels[band] = _encode(max(0.08, liquid_light - 0.16))
        # Sealed samples carry a bright seal cap above the tube.
        if SEALED[index]:
            cap = glass & (y >= TOP_ROW - 8) & (y <= TOP_ROW - 2)
            pixels[cap] = _encode(0.62)

    pixels += rng.normal(0, 0.8, size=pixels.shape)
    rgb = np.rint(np.clip(pixels, 0, 255)).astype(np.uint8)
    return rgb


def dye_frames():
    at = datetime(2026, 11, 29, 2, 40, tzinfo=timezone.utc)
    labels = ("D-12 · Dye reference rack", "D-12 · Independent same-grid repeat")
    output = []
    for index, label in enumerate(labels):
        valid = np.ones((HEIGHT, WIDTH), dtype=bool)
        scene = Scene.read({
            "name": label, "captured_at": (at + timedelta(minutes=9 * index)).isoformat(),
            "orientation": "upright", "light_mode": "transmitted",
            "instrument": "Synthetic transmitted-light dye capillary rack",
            "specimen_kind": "capillary-image" if index == 0 else "capillary-repeat",
            "specimen_part": "tube-window", "mm_per_pixel": 0.02,
            "notes": "Procedural dye rack with grey-code calibration and sealed retained samples.",
        }, synthetic=True)
        output.append(Frame(rack_image(repeat=index == 1), valid, scene))
    return output
