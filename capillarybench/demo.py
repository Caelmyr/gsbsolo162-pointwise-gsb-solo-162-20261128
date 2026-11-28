"""Procedural water meniscus images on a transmitted-light rack."""
from datetime import datetime, timedelta, timezone

import numpy as np

from .frame import Frame, Scene


TRAINING_SOURCE = "capillarybench-water-c8-v1"
TRAINING_LABEL = "C-8 · Synthetic capillary rack"
WIDTH, HEIGHT = 466, 288
TUBES = ((69, 21, 109), (133, 17, 120), (198, 19, 100),
         (262, 18, 131), (325, 21, 106), (389, 16, 119))


def rack_image(index):
    y, x = np.indices((HEIGHT, WIDTH))
    pixels = np.zeros((HEIGHT, WIDTH), dtype=float) + 191.
    plate = (x >= 28) & (x <= 436) & (y >= 44) & (y <= 251)
    pixels[plate] = 169.
    for i, (c, w, h) in enumerate(TUBES):
        dx = abs(x-c)
        glass = (dx <= w) & (y >= 50) & (y <= 238)
        pixels[glass] = 221-16*dx[glass]/w
        pixels[glass & (dx >= w-3)] = 91+3*(i%2)
        liquid_line = h - np.rint(2*(dx/w)**2) + (index in (1, 3) and i == 4)
        liquid = glass & (y >= liquid_line) & (dx < w-3)
        pixels[liquid] = 121 - 19*dx[liquid]/w
        refraction = glass & (dx == w-6) & (y > h+10)
        pixels[refraction] += 21
        bubble = (((x-(c+3))/4)**2 + ((y-(h+43))/5)**2 < 1) & liquid
        if i in (1, 4):
            pixels[bubble] += 106
    support_rack = (x >= 31) & (x <= 433) & (((y >= 240) & (y <= 245)) | ((y >= 45) & (y <= 48)))
    pixels[support_rack] = 98
    pixels += np.random.default_rng(431+index).normal(0, .75, size=pixels.shape)
    values = np.stack([pixels*.989, pixels, pixels*1.008+2.], axis=-1)
    return np.rint(np.clip(values, 0, 255)).astype(np.uint8)


def survey_frames():
    at = datetime(2026, 11, 28, 3, 11, tzinfo=timezone.utc)
    labels = ("C-8 · Original capillaries", "C-8 · Rack repeat", "C-8 · Clear reference", "C-8 · Second rack repeat")
    output = []
    for index, label in enumerate(labels):
        native = np.ones((HEIGHT, WIDTH), dtype=bool)
        if index in (1, 3):
            native[107:111, 325:329] = False
        scene = Scene.read({
            "name": label, "captured_at": (at+timedelta(minutes=6*index)).isoformat(),
            "orientation": "upright", "light_mode": "transmitted",
            "instrument": "Synthetic transmitted-light water capillary rack",
            "specimen_kind": "capillary-image" if index == 0 else "capillary-repeat",
            "specimen_part": "tube-window", "mm_per_pixel": .02,
            "notes": "Procedural captures of optical meniscus and tube wall cues.",
        }, synthetic=True)
        output.append(Frame(rack_image(index), native, scene))
    return output
