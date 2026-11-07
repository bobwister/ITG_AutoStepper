"""The camera that sees the painted pad of the picture in picture as it is drawn.

    python tools/pip_camera.py

The 3D robot (autostepper/web/robot3d.js) is drawn over the pad image: its feet must land on the
painted keys. This fits a pinhole camera to the outline of the four keys (``KEYS`` of
tools/cut_assets.py), and prints the constants to copy into ``PAD_CAMERA`` of robot3d.js.

Units: one panel pitch (centre to centre) in the world, pad-image pixels on the image. The pad is
seen from behind, centred: the camera is on its axis, without roll. The painting is no exact
perspective, so its principal point is poorly constrained: it is set at the middle of the stage, as
for any render, which leaves the fit within 5 pixels of the outline (on 425).
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cut_assets import KEYS  # noqa: E402

PAD_SIZE = (425, 236)
# Panel centres on the floor: x to the right, z toward the camera (Down is the nearest key).
CENTRES = {"left": (-1, 0), "down": (0, 1), "up": (0, -1), "right": (1, 0)}
# style.css for a picture in picture 400 px wide: the stage, and the pad in it (width 101 %, top 56 %).
STAGE = (368, 514)
PAD_LEFT, PAD_WIDTH, PAD_TOP = -0.005, 1.01, 0.56


def outline(half: float) -> tuple[np.ndarray, np.ndarray]:
    """The corners of the keys, on the floor and in the image, in the order of KEYS."""
    floor, image = [], []
    for key, corners in KEYS.items():
        x, z = CENTRES[key]
        # KEYS go far left, far right, near right, near left.
        for (dx, dz), pixel in zip(((-1, -1), (1, -1), (1, 1), (-1, 1)), corners):
            floor.append((x + dx * half, 0.0, z + dz * half))
            image.append(pixel)
    return np.array(floor), np.array(image, dtype=float)


def project(points: np.ndarray, height: float, distance: float, pitch: float, focal: float,
            centre: tuple[float, float]) -> np.ndarray:
    """Pixels of points seen from (0, height, distance), looking toward -z and down by `pitch`."""
    forward = np.array([0, -np.sin(pitch), -np.cos(pitch)])
    up = np.array([0, np.cos(pitch), -np.sin(pitch)])
    offset = points - np.array([0, height, distance])
    depth = offset @ forward
    return np.stack([centre[0] + focal * offset[:, 0] / depth, centre[1] - focal * (offset @ up) / depth], axis=1)


def main() -> None:
    scale = PAD_WIDTH * STAGE[0] / PAD_SIZE[0]
    centre = (PAD_SIZE[0] / 2 - PAD_LEFT * STAGE[0] / scale, (STAGE[1] / 2 - PAD_TOP * STAGE[1]) / scale)

    def errors(values: np.ndarray) -> np.ndarray:
        height, distance, pitch, focal, half = values
        floor, image = outline(half)
        return (project(floor, height, distance, pitch, focal, centre) - image).ravel()

    fit = least_squares(errors, [3.0, 4.0, 0.7, 400.0, 0.45])
    height, distance, pitch, focal, half = fit.x
    error = np.linalg.norm(errors(fit.x).reshape(-1, 2), axis=1)
    print(f"// tools/pip_camera.py: {np.sqrt((error ** 2).mean()):.1f} px off the keys on average, {error.max():.1f} at most")
    print(f"const PAD_CAMERA = {{ height: {height:.4f}, distance: {distance:.4f}, pitch: {pitch:.4f}, "
          f"focal: {focal:.2f}, centre: [{centre[0]:.2f}, {centre[1]:.2f}] }};")
    print(f"// Lit part of a key: {2 * half:.3f} of a panel pitch.")


if __name__ == "__main__":
    main()
