"""Finding the exact place of a headphone badge on the page image."""

import numpy as np

from read_with_me.box import Box
from read_with_me.line_fitting import PIXELS_PER_POINT, Pixels


def snap_to_ring(pixels: Pixels, box: Box) -> Box:
    """Claude sees only roughly where a badge is. Moves the box to the badge's purple ring,
    if it is near."""
    height, width = pixels.shape[:2]
    center_x, center_y = (box.left + box.right) / 2 * width, box.middle * height
    red, green, blue = (pixels[..., channel].astype(int) for channel in range(3))
    purple = (blue - green > 50) & (red - green > 15) & (green < 130)
    angles = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    reach = 9 * PIXELS_PER_POINT
    shifts = np.arange(-reach, reach + 1, 2)
    best_share, best_box = 0.55, box  # at least this share of the circle must be purple
    for radius in np.arange(10 * PIXELS_PER_POINT, 15 * PIXELS_PER_POINT, 2):
        circle_y = center_y + shifts[:, None] + radius * np.sin(angles)
        circle_x = center_x + shifts[:, None] + radius * np.cos(angles)
        rows = np.clip(circle_y.astype(int), 0, height - 1)
        columns = np.clip(circle_x.astype(int), 0, width - 1)
        shares = purple[rows[:, None, :], columns[None, :, :]].mean(axis=2)
        row, column = np.unravel_index(shares.argmax(), shares.shape)
        if shares[row, column] > best_share:
            best_share = float(shares[row, column])
            x, y = float(center_x + shifts[column]), float(center_y + shifts[row])
            outer = float(radius) + 0.6 * PIXELS_PER_POINT  # the circle found is inside the ring
            best_box = Box(
                (x - outer) / width, (y - outer) / height, (x + outer) / width, (y + outer) / height
            ).within_page()
    return best_box
