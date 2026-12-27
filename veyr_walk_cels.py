"""Register Veyr's illustrated walk and stopping cels for the offline atlas."""
from bisect import bisect_right
from dataclasses import dataclass

from PIL import Image


@dataclass(frozen=True)
class Drawing:
    image: Image.Image
    ankle: float
    center: float
    floor: float
    scale: float


# Coordinates refer to the unscaled drawings, measured at the loaded ankle
# (heel at contact, toe at push-off), torso center and floor.
WALK_KEYS = (
    (239, 195, 349), (182, 198, 348), (188, 198, 348), (186, 200, 348),
    (137, 199, 346), (136, 199, 345), (229, 199, 345), (188, 198, 347),
    (181, 198, 347), (179, 197, 347), (161, 197, 348), (248, 198, 348),
)
BRAKE_KEYS = (
    (297, 233, 425), (260, 231, 423), (205, 233, 424), (202, 232, 424),
    (203, 233, 425), (207, 234, 425), (213, 230, 425), (214, 230, 425),
)

# Distance in stage units for each drawing. The next heel contact begins a
# fresh support position.
STEPS = (
    ((0, 0), (6.6, 6), (12.2, 7), (19, 1), (23.0, 2), (28.7, 4)),
    ((0, 11), (7.4, 6), (13.5, 7), (19.9, 8), (24.3, 9), (28.9, 10)),
)
STEP_LENGTH = 36.
BRAKE = ((0, 0), (5, 1), (14, 2), (18, 3), (24, 4), (29, 5), (33, 6), (36, 7))
LAUNCH = ((0, 7), (3.3, 6), (7.0, 5), (11.4, 4))


def load_drawings(sheet, rows, keys, scale):
    images = []
    for row in range(rows):
        for column in range(4):
            bounds = (sheet.width * column // 4, sheet.height * row // rows,
                      sheet.width * (column + 1) // 4, sheet.height * (row + 1) // rows)
            image = sheet.crop(bounds)
            opacity = image.getchannel("A")
            opacity = opacity.point(lambda value: round(max(0, min(255, (value - 58) * 1.36))))
            image.putalpha(opacity)
            ankle, center, floor = keys[len(images)]
            images.append(Drawing(image, ankle, center, floor, scale))
    return images


class WalkCels:
    """Draw intact, timed cels and register the stance foot against travel."""

    def __init__(self, walk_sheet, brake_sheet, standing):
        self.walk = load_drawings(walk_sheet, 3, WALK_KEYS, 195 / 334)
        self.brake = load_drawings(brake_sheet, 2, BRAKE_KEYS, 194 / 406)
        self.standing = standing

    def draw(self, distance, travel, departing=False):
        # A few preparation cels shift weight before the first outbound stride.
        if departing and distance <= 14:
            if distance < 2.5:
                return self.standing
            start = bisect_right([position for position, _ in LAUNCH], distance) - 1
            return self.place(self.brake[LAUNCH[start][1]], 0.)
        if not departing and distance >= 72:
            local = (distance - 72) * 36 / (travel - 72)
            if local >= 34:
                return self.standing
            start = bisect_right([position for position, _ in BRAKE], local) - 1
            key = self.brake[BRAKE[start][1]]
            first = self.brake[0]
            slide = (first.ankle - first.center) * first.scale - (key.ankle - key.center) * key.scale
            slide -= local * self.standing.width / 108
            return self.place(key, max(-5., min(5., slide)) * min(1., (34-local) / 6))

        position = distance - 14 if departing else distance
        step, phase = divmod(position, STEP_LENGTH)
        keys = STEPS[int(step) % len(STEPS)]
        start = bisect_right([time for time, _ in keys], phase) - 1
        key = self.walk[keys[start][1]]
        first = self.walk[keys[0][1]]
        contact = (first.ankle - first.center) * first.scale
        slide = contact - (key.ankle - key.center) * key.scale - phase * self.standing.width / 108
        # A cel stays readable on twos. Small registration offsets limit
        # projected foot drift without freezing the torso between drawings.
        return self.place(key, max(-6., min(6., slide)) * .7)

    def place(self, pose, shift):
        size = self.standing.width
        inverse = 1 / pose.scale
        point = size * .5 + shift
        floor = size - 1.2
        return pose.image.transform(
            (size, size), Image.Transform.AFFINE,
            (inverse, 0, pose.center - point * inverse, 0, inverse, pose.floor - floor * inverse),
            Image.Resampling.BICUBIC,
        )

