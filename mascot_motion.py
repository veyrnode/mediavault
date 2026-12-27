"""Layered animation of the original MediaVault character."""

import math
from dataclasses import dataclass

from PIL import Image, ImageDraw


# Elbow, wrist, and glove angle in the character's 160-unit artwork.
ARMS = {
    "relaxed": ((20, 91, 23, 111, 152), (141, 91, 137, 111, 203)),
    "hips": ((12, 91, 32, 104, 79), (148, 91, 128, 104, 281)),
    "folded": ((23, 105, 101, 94, 72), (137, 107, 59, 99, 254)),
    "wave": ((13, 69, 17, 44, -30), (143, 92, 136, 109, 207)),
    "dance": ((21, 64, 13, 67, -37), (139, 62, 148, 65, 36)),
    "peek": ((23, 93, 34, 109, 142), (135, 71, 121, 51, 15)),
    "focus": ((16, 94, 37, 105, 75), (143, 97, 122, 80, -12)),
    "cheer": ((18, 68, 23, 43, -34), (142, 68, 137, 43, 34)),
    "resolve": ((18, 93, 36, 90, 59), (141, 103, 128, 113, 204)),
    "open_world": ((20, 84, 11, 72, -58), (140, 84, 149, 72, 58)),
    "offer": ((19, 95, 31, 108, 146), (143, 83, 145, 57, 34)),
}
RESTS = ("relaxed", "hips", "relaxed", "folded")
HOLD_TIMES = (10, 8, 8, 9)
REST_PERIOD = sum(HOLD_TIMES)
INK, WHITE, LAVENDER = "#322059", "#FFF9FF", "#D7CAFA"


def ease(value):
    value = min(1.0, max(0.0, value))
    return value * value * (3 - 2 * value)


def rest_arms(seconds):
    clock = seconds % REST_PERIOD
    for index, hold in enumerate(HOLD_TIMES):
        if clock < hold:
            previous = RESTS[index - 1] if seconds >= REST_PERIOD or index else RESTS[0]
            return mix_arms(ARMS[previous], ARMS[RESTS[index]], ease(clock / .68))
        clock -= hold
    return ARMS["relaxed"]


def mix_arms(first, second, weight):
    if weight <= 0:
        return first
    if weight >= 1:
        return second
    arms = []
    for start, end in zip(first, second):
        points = tuple(a + (b - a) * weight for a, b in zip(start[:4], end[:4]))
        rotation = (end[4] - start[4] + 180) % 360 - 180
        arms.append((*points, start[4] + rotation * weight))
    return tuple(arms)


def action_arms(action, rest, phase):
    edge = ease(min(phase, 1 - phase) * 7)
    if action == "wave":
        upper = math.sin(phase * math.tau * 3.2)
        left, right = ARMS["wave"]
        ex, ey, wx, wy, angle = left
        raised = ex + upper * 2, ey, wx + upper * 7, wy - upper * 1.7, angle + upper * 37
        return mix_arms(rest, (raised, right), edge)
    if action == "dance":
        # Phase offset travels from the left wrist through the shoulders to the right wrist.
        motion = phase * math.tau * 1.85
        moving = []
        for side, (ex, ey, wx, wy, angle) in enumerate(ARMS["dance"]):
            beat = motion - side * 2.45
            moving.append((ex, ey + 13 * math.sin(beat - .8), wx,
                           wy + 23 * math.sin(beat), angle + 52 * math.cos(beat)))
        return mix_arms(rest, moving, edge)
    return rest


@dataclass(frozen=True)
class ReactionPose:
    arms: tuple
    look: float
    shift: float = 0
    drop: float = 0
    tilt: float = 0
    squash: float = 0
    step: float = 0
    air: float = 0
    expression: str = "neutral"
    mouth: float = 0


def peek_pose(rest, phase):
    # A quick anticipation, then shoulder and eyes lead the lean towards the link.
    reach = ease((phase - .07) / .16) * (1 - ease((phase - .68) / .28))
    anticipation = math.sin(math.pi * min(1, phase / .13))
    settle = math.sin((phase - .21) * 28) * max(0, 1 - (phase - .21) * 7) if phase > .21 else 0
    return ReactionPose(
        mix_arms(rest, ARMS["peek"], reach), reach, shift=18 * reach - 3.4 * anticipation,
        drop=-7 * reach + 3 * anticipation, tilt=.22 * reach + .028 * settle,
        squash=.42 * anticipation, step=-.55 * reach, expression="curious" if reach > .3 else "neutral",
    )


def focus_pose(rest, elapsed):
    weight = ease(elapsed / .46)
    breath = math.sin(elapsed * 2.4)
    nod = math.sin(math.pi * min(1, (elapsed % 5.3) / .48)) ** 2 if elapsed >= .65 else 0
    return ReactionPose(
        mix_arms(rest, ARMS["focus"], weight), .56 * weight,
        shift=3 * weight, drop=(1.5 * breath + 3.4 * nod) * weight,
        tilt=(.074 + .045 * nod) * weight, expression="focused",
    )


def celebration_pose(rest, phase):
    energy = ease(phase / .12) * (1 - ease((phase - .68) / .32))
    flight = min(1, max(0, (phase - .15) / .28))
    air = 21 * (4 * flight * (1 - flight))
    takeoff = math.sin(math.pi * min(1, phase / .16)) ** 2
    landing = math.sin(math.pi * min(1, max(0, (phase - .42) / .18))) ** 2
    swing = math.sin(math.pi * min(1, max(0, (phase - .10) / .47)))
    arms = mix_arms(rest, ARMS["cheer"], energy * (.38 + .62 * swing))
    return ReactionPose(
        arms, 0, shift=4.5 * swing, drop=6 * takeoff + 6.5 * landing,
        tilt=-.14 * swing + .065 * landing, squash=1.28 * takeoff + 1.65 * landing - air / 46,
        step=.7 * swing, air=air, expression="happy" if energy > .28 else "neutral",
    )


MOTTO_OPEN, MOTTO_ACCENT, MOTTO_HOLD, MOTTO_END = 1.05, 2.45, 5.80, 6.55


def motto_pose(rest, elapsed):
    """Gather the pose, open the hands on the first clause, then offer the world forward."""
    gather = ease(elapsed / .49)
    open_arms = ease((elapsed - .72) / .70)
    extend = ease((elapsed - 2.19) / .62)
    release = ease((elapsed - MOTTO_HOLD) / (MOTTO_END - MOTTO_HOLD))
    attention = gather * (1 - release)
    arms = mix_arms(rest, ARMS["resolve"], gather)
    arms = mix_arms(arms, ARMS["open_world"], open_arms)
    arms = mix_arms(arms, ARMS["offer"], extend)
    arms = mix_arms(arms, rest, release)

    def accent(center, width):
        return math.exp(-((elapsed - center) / width) ** 2)

    lean = accent(2.64, .30) * attention
    breath = math.sin(elapsed * 3.1) * attention
    # Each accented syllable opens the smile, then it holds during the reading beat.
    mouth = max(accent(center, width) * height for center, width, height in (
        (1.12, .09, .43), (1.34, .10, .81), (1.61, .085, .54),
        (1.86, .13, .92), (2.47, .12, 1), (2.77, .09, .65),
    ))
    return ReactionPose(
        arms, 0, shift=-3.0 * gather * (1 - open_arms) + 3.8 * extend * (1 - release),
        drop=(3.6 * (1 - open_arms) - 3.1 * open_arms) * attention + 3.8 * lean + .7 * breath,
        tilt=(-.09 * gather * (1 - open_arms) + .075 * extend) * (1 - release) + .065 * lean,
        squash=.50 * gather * (1 - open_arms) + .31 * lean, expression="determined" if attention > .23 else "neutral",
        mouth=mouth if attention > .23 else 0,
    )


class MascotMotion:
    SIZE = 160
    FACE_RECT = (218, 306, 1008, 944)

    def __init__(self, source):
        box = self.FACE_RECT
        face = source.crop(box).convert("RGBA")
        pen = ImageDraw.Draw(face)
        # Remove the thin slivers of the original arms; the rest is the original purple logo.
        pen.rectangle((0, 0, 5, face.height), fill=(0, 0, 0, 0))
        pen.rectangle((face.width - 6, 0, face.width, face.height), fill=(0, 0, 0, 0))
        pen.rectangle((0, 517, 155, face.height), fill=(0, 0, 0, 0))
        pen.rectangle((640, 517, face.width, face.height), fill=(0, 0, 0, 0))
        self.face = face.resize((101, 82), Image.Resampling.LANCZOS)

    @staticmethod
    def _curve(start, joint, end):
        # A quadratic that actually goes through the elbow or knee at its midpoint.
        control = (2 * joint[0] - (start[0] + end[0]) / 2,
                   2 * joint[1] - (start[1] + end[1]) / 2)
        return [tuple((1 - t) ** 2 * a + 2 * (1 - t) * t * b + t * t * c
                      for a, b, c in zip(start, control, end))
                for t in (point / 16 for point in range(17))]

    def render(self, size, arms, look, eyelids, shift, drop, tilt, pressure, step=0,
               air=0, expression="neutral", mouth=0):
        canvas = Image.new("RGBA", (self.SIZE, self.SIZE))
        pen = ImageDraw.Draw(canvas)
        shorten = 1 - pressure * .055
        cosine, sine = math.cos(tilt), math.sin(tilt)

        def place(x, y):
            dx, dy = x - 80, (y - 82) * shorten
            return 80 + shift + dx * cosine - dy * sine, 82 + drop + dx * sine + dy * cosine

        def oval(x, y, rx, ry, fill, outline=None):
            pen.ellipse((round(x - rx), round(y - ry), round(x + rx), round(y + ry)),
                        fill=fill, outline=outline)

        def tube(points, width, colour):
            pen.line(points, fill=colour, width=width, joint="curve")
            for x, y in (points[0], points[-1]):
                oval(x, y, width / 2, width / 2, colour)

        for sign in (-1, 1):
            toe = 80 + sign * (34 + abs(step) * 4)
            lift = air * (.24 if sign < 0 else .44) + max(0, sign * step) * 7
            foot = (toe - sign * 2, 141 - lift)
            leg = self._curve(place(80 + sign * 38, 101),
                              (toe + sign * (4 + 3 * pressure), 125 - lift * .35), foot)
            tube(leg, 8, INK)
            tube(leg, 5, WHITE)
            oval(toe + sign * 3, 145 - lift, 11.5, 6, LAVENDER, INK)
            oval(toe + sign * 3, 143.5 - lift, 9, 3.5, WHITE)

        head = self.face.copy()
        face = ImageDraw.Draw(head)
        for x, y in ((27, 19), (76, 20)):
            body = head.getpixel((x - 6, y))
            face.rectangle((x - 5, y - 6, x + 5, y + 6), fill=body)
            opening = max(0, (5.6 if expression == "curious" else 4.7) * (1 - eyelids))
            if opening < 1:
                face.arc((x - 3, y - 2, x + 3, y + 3), 15, 165, fill=INK, width=1)
            else:
                face.ellipse((x - 3.5, y - opening, x + 3.5, y + opening), fill="#F9EBCC")
                pupil = x + look * 1.65
                pupil_y = y + (1.1 if expression == "focused" else -.8 if expression == "curious" else 0)
                face.ellipse((pupil - 1.45, pupil_y - opening * .60, pupil + 1.45,
                              pupil_y + opening * .59), fill="#231437")
                face.point((round(pupil), round(y - opening * .38)), fill="white")
            if expression == "happy":
                face.ellipse((x - 5, y + 6, x + 5, y + 9), fill="#BE83FF")
            elif expression == "determined":
                slope = 1 if x < 50 else -1
                face.line((x - 4, y - 7 - slope, x + 3, y - 7 + slope),
                          fill=INK, width=1)
        if expression == "determined" and mouth > .16:
            depth = round(3 * mouth)
            face.polygon(((44, 27), (48, 30), (52, 30), (57, 27), (55, 32),
                          (51, 33 + depth), (47, 33), (45, 30)), fill="#231437")
            if depth >= 2:
                face.line((48, 33, 52, 33), fill="#E697E8", width=1)
        if expression == "happy":
            face.polygon(((44, 27), (48, 30), (52, 30), (57, 27), (53, 33), (49, 34),
                          (46, 32)), fill="#231437")
            face.line((48, 32, 52, 32), fill="#E697E8", width=1)
        head = head.resize((101, round(82 * shorten)), Image.Resampling.BICUBIC)
        head = head.rotate(-math.degrees(tilt), resample=Image.Resampling.BICUBIC, expand=True)
        hx, hy = place(80, 80)
        canvas.alpha_composite(head, (round(hx - head.width / 2), round(hy - head.height / 2)))

        for side, (ex, ey, wx, wy, angle) in enumerate(arms):
            shoulder = place(30 if side == 0 else 130, 73)
            elbow = place(ex, ey)
            wrist = place(wx, wy)
            line = self._curve(shoulder, elbow, wrist)
            tube(line, 8, INK)
            tube(line, 5, WHITE)
            rad = math.radians(angle) + tilt
            dx, dy = math.sin(rad), -math.cos(rad)
            x, y = wrist
            palm = (x + dx * 3, y + dy * 3)
            oval(*palm, 5.3, 5.3, LAVENDER, INK)
            for offset, length in ((-3.1, 7.1), (0, 9), (3.0, 7.3)):
                root = (palm[0] + dy * offset * .65, palm[1] - dx * offset * .65)
                end = (x + dx * length + dy * offset, y + dy * length - dx * offset)
                tube([root, end], 4, INK)
                tube([root, end], 2, WHITE)
            oval(*palm, 3.8, 3.8, WHITE)

        return canvas.resize((size, size), Image.Resampling.LANCZOS)
