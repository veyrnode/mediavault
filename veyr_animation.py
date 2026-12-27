"""Build the in-app Veyr atlas from intact, illustrated poses.

The exporter registers the illustrated key poses and fills the gaps with
landmark-guided in-betweens. The app only needs the finished sprite atlas.
"""
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

ATLAS_COLUMNS = 8
TRAVEL = 112
GUEST_GROUPS = (
    ("walk_right", 66), ("reach", 24), ("pet", 72),
    ("release", 24), ("turn", 13), ("walk_left", 62),
)

# 108-unit stage sprite. The origins register torsos and feet between painted cels.
PET_ORIGINS = ((306,490), (245,490), (180,490), (308,491), (244,491), (180,491))
PET_SCALE = 108 / 484
TILE = 208
# Shoulder, elbow, cuff, heel of the hand, knuckles and fingertips. Marking
# both edges of the sleeve avoids blending a bent elbow into a second arm.
HAND_POINTS = (
    ((117,56),(122,76),(129,103),(132,106),(133,111),(130,118)),
    ((117,56),(127,73),(136,88),(139,91),(142,97),(144,103)),
    ((117,56),(126,74),(143,76),(149,77),(158,75),(167,78)),
    ((117,56),(125,69),(137,59),(142,54),(152,49),(160,50)),
    ((118,56),(125,69),(137,60),(143,56),(150,51),(157,52)),
    ((118,56),(126,70),(140,62),(146,60),(154,57),(164,59)),
    ((118,56),(127,71),(144,69),(150,67),(159,65),(168,68)),
    ((118,56),(124,70),(135,59),(142,54),(149,49),(156,50)),
)

# Stable areas stay pinned around the animated limbs.
HAND_PINS = ((104,22),(102,44),(87,82),(86,114),(109,104),(113,129),(116,169),
             (83,196),(119,196),(61,193),(72,156),(94,92))


def make_tweener(size):
    """Offline-only registered morph. Both samplers converge on the same silhouette."""
    import numpy as np
    from scipy.ndimage import map_coordinates

    y, x = np.indices((size, size), dtype=np.float32)
    ratio = size / TILE

    def warp(sprite, source, target, radius):
        source = np.asarray(source, dtype=np.float32) * ratio
        target = np.asarray(target, dtype=np.float32) * ratio
        dx = np.zeros_like(x)
        dy = np.zeros_like(y)
        weight = np.full_like(x, 1.e-5)
        sigma = 2 * (radius * ratio) ** 2
        for (sx, sy), (tx, ty) in zip(source, target):
            distance = (x - tx) ** 2 + (y - ty) ** 2
            influence = np.exp(-distance / sigma) / (distance + 6) ** 1.15
            dx += influence * (sx - tx)
            dy += influence * (sy - ty)
            weight += influence
        coordinates = (y + dy / weight, x + dx / weight)
        array = np.asarray(sprite, dtype=np.float32) / 255
        array[:, :, :3] *= array[:, :, 3:]
        return np.stack([map_coordinates(array[:, :, channel], coordinates, order=1, mode="constant")
                         for channel in range(4)], axis=-1)

    def tween(first, second, first_marks, second_marks, pins, amount, radius):
        if amount <= 1.e-5 or first is second:
            return first
        if amount >= 1 - 1.e-5:
            return second
        # Two hard alpha outlines would ghost. Match the limbs first, then
        # use the common time weight for premultiplied paint and coverage.
        between = tuple((ax + (bx - ax) * amount, ay + (by - ay) * amount)
                        for (ax, ay), (bx, by) in zip(first_marks, second_marks))
        target = (*between, *pins)
        a = warp(first, (*first_marks, *pins), target, radius)
        b = warp(second, (*second_marks, *pins), target, radius)
        rgba = a * (1 - amount) + b * amount
        alpha = rgba[:, :, 3:]
        rgba[:, :, :3] /= np.maximum(alpha, 1.e-5)
        # Thin unmatched fringes on the sleeve or coat should not linger as ghosts.
        alpha[:] = np.clip((alpha - .055) / .945, 0, 1)
        return Image.fromarray(np.uint8(np.clip(rgba * 255 + .5, 0, 255)))

    return tween


def smooth(value):
    value = max(0.0, min(1.0, value))
    return value * value * (3 - 2 * value)


def walk_distance(progress):
    # Short acceleration and braking ramps, with an even pace between them.
    ramp = .22
    progress = max(0.0, min(1.0, progress))
    shoulder = min(progress, 1 - progress)
    if shoulder < ramp:
        ratio = shoulder / ramp
        edge = ramp * ratio ** 3 * (1 - ratio / 2)
        fraction = edge if progress < .5 else 1 - ramp - edge
    else:
        fraction = progress - ramp / 2
    return TRAVEL * fraction / (1 - ramp)


def walk_weight(progress, departing=False):
    distance = walk_distance(progress)
    contacts = (14, 50, 86) if departing else (0, 36, 72, 99)
    landing = min(abs(distance - contact - 2) for contact in contacts)
    return smooth(1 - landing / 4.5)


def cells(sheet, rows, columns):
    width, height = sheet.size
    result = []
    for row in range(rows):
        for column in range(columns):
            bounds = (width * column // columns, height * row // rows,
                      width * (column + 1) // columns, height * (row + 1) // rows)
            result.append(sheet.crop(bounds))
    return result


def trimmed(sprite, threshold, floor):
    # The reference sheet includes alignment marks below the soles.
    if floor is not None:
        sprite = sprite.crop((0, 0, sprite.width, floor))
    alpha = sprite.getchannel("A")
    gate = alpha.point(lambda value: round(max(0, min(1, (value - threshold) / 40)) * 255))
    sprite.putalpha(ImageChops.multiply(alpha, gate))
    return sprite


def registered(sprite, size, origin, scale, *, side=1, dx=0, dy=0, angle=0):
    unit = size / 108
    sprite_scale = scale * unit
    anchor_x = size / 2 + dx * unit
    anchor_y = size + dy * unit
    inverse = 1 / sprite_scale
    rendered = sprite.transform(
        (size, size), Image.Transform.AFFINE,
        (inverse, 0, origin[0] - anchor_x * inverse,
         0, inverse, origin[1] - anchor_y * inverse), Image.Resampling.BICUBIC,
    )
    if angle:
        rendered = rendered.rotate(angle, resample=Image.Resampling.BICUBIC, center=(anchor_x, anchor_y))
    return ImageOps.mirror(rendered) if side == -1 else rendered


def walking(cels, count, side):
    for frame in range(count):
        clock = frame / (count - 1)
        sprite = cels.draw(walk_distance(clock), TRAVEL, departing=side == -1)
        yield ImageOps.mirror(sprite) if side == -1 else sprite


def pose_at(sheet, size, index, **kwargs):
    return registered(sheet[index], size, PET_ORIGINS[index], PET_SCALE, **kwargs)


def gesture(cels, keys, tween, count):
    start = 0
    for index in range(count):
        phase = index / (count - 1)
        while phase > keys[start + 1][0]:
            start += 1
        t0, first = keys[start]
        t1, second = keys[start + 1]
        amount = smooth((phase - t0) / (t1 - t0))
        yield tween(cels[first], cels[second], HAND_POINTS[first], HAND_POINTS[second],
                    HAND_PINS, amount, radius=11)


def turn(poses, size, count):
    for index in range(count):
        phase = index / (count - 1)
        # A small head-and-shoulder anticipation before the clean change of facing.
        turn_in = math.sin(math.pi * phase)
        side = 1 if phase < .5 else -1
        yield pose_at(poses, size, 0, side=side, dx=-2.6 * turn_in,
                      dy=1.5 * turn_in, angle=-1.9 * turn_in)


def load_lifts(sheet):
    """Register the three intermediate arm drawings to the standing pose."""
    result = []
    for sprite in cells(sheet, 1, 3):
        alpha = sprite.getchannel("A").point(lambda value: 255 if value > 150 else 0)
        _, top, _, floor = alpha.getbbox()
        _, _, right, _ = alpha.crop((0, floor - 18, sprite.width, floor)).getbbox()
        sprite = trimmed(sprite, 90, floor)
        result.append((sprite, (right - (floor - top) * .155, floor), 108 / (floor - top)))
    return result


def build_guest_frames(pet, lift_sheet, walk_sheet, stop_sheet, size, tween):
    from veyr_walk_cels import WalkCels

    poses = [trimmed(sprite, 135, PET_ORIGINS[i][1]) for i, sprite in enumerate(cells(pet, 2, 3))]
    lifts = load_lifts(lift_sheet)
    hand_keys = [
        pose_at(poses, size, 0),
        *(registered(sprite, size, origin, scale) for sprite, origin, scale in lifts),
        *(pose_at(poses, size, index) for index in (2, 3, 4, 5)),
    ]
    walk = WalkCels(walk_sheet, stop_sheet, hand_keys[0])
    return (
        walking(walk, GUEST_GROUPS[0][1], 1),
        gesture(hand_keys, ((0,0),(.23,1),(.48,2),(.72,3),(.86,4),(1,5)), tween, GUEST_GROUPS[1][1]),
        gesture(hand_keys, ((0,5),(.10,5),(.87,6),(1,6)), tween, GUEST_GROUPS[2][1]),
        gesture(hand_keys, ((0,6),(.27,7),(.43,3),(.66,2),(.82,1),(1,0)), tween, GUEST_GROUPS[3][1]),
        turn(poses, size, GUEST_GROUPS[4][1]),
        walking(walk, GUEST_GROUPS[5][1], -1),
    )


if __name__ == "__main__":
    assets = Path(__file__).with_name("assets")
    tile = TILE
    with (
        Image.open(assets / "veyr-poses-pet.png") as pet,
        Image.open(assets / "veyr-poses-lift.png") as lifts,
        Image.open(assets / "veyr-walk-cycle-cels.png") as walk,
        Image.open(assets / "veyr-walk-stop-cels.png") as stop,
    ):
        groups = build_guest_frames(
            pet.convert("RGBA"), lifts.convert("RGBA"), walk.convert("RGBA"), stop.convert("RGBA"),
            tile, make_tweener(tile),
        )
    count = sum(length for _, length in GUEST_GROUPS)
    atlas = Image.new("RGBA", (ATLAS_COLUMNS * tile, math.ceil(count / ATLAS_COLUMNS) * tile))
    index = 0
    for (name, length), frames in zip(GUEST_GROUPS, groups):
        group = list(frames)
        if len(group) != length:
            raise ValueError(f"{name} has {len(group)} drawings, expected {length}")
        for frame in group:
            atlas.paste(frame, (index % ATLAS_COLUMNS * tile, index // ATLAS_COLUMNS * tile))
            index += 1
    target = assets / "veyr-visit-sprites.webp"
    temporary = target.with_suffix(".tmp")
    atlas.save(temporary, format="WEBP", lossless=True, method=5)
    temporary.replace(target)
