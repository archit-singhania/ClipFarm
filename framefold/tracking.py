"""Motion-guided crop paths for a single shot. Coordinates use display orientation."""
from functools import lru_cache
import math
import statistics

GRID_W, GRID_H = 48, 32
SAMPLE_FPS = 6


@lru_cache(maxsize=1)
def visual_detector():
    """Return the optional local face detector, or None on minimal installs."""
    try:
        import cv2
        import numpy
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        return (cascade, numpy) if not cascade.empty() else None
    except (ImportError, OSError):
        return None


def face_context(frames, detector, width, height):
    """Find persistent face positions and evidence of an inset in this shot."""
    cascade, np = detector
    samples = np.frombuffer(frames, dtype=np.uint8).reshape((-1, height, width))
    votes = {}
    centers = []
    multiple = 0
    for frame in samples:
        faces = cascade.detectMultiScale(frame, scaleFactor=1.1, minNeighbors=5, minSize=(17, 17))
        if len(faces) > 1:
            multiple += 1
        if len(faces) != 1:
            continue
        x, y, w, h = faces[0]
        cx, cy = (x+w/2)/width, (y+h/2)/height
        centers.append((cx,cy,w/width))
        if .24 < cx < .76 or .30 < cy < .70 or w/width > .18:
            continue
        right, bottom = cx > .5, cy > .5
        # Require a visible inset edge in both directions before splitting.
        x_range = range(int(width*.64), int(width*.82)) if right else range(int(width*.18), int(width*.36))
        y_range = range(int(height*.58), int(height*.80)) if bottom else range(int(height*.20), int(height*.42))
        pixels = frame.astype(np.int16)
        y_band = slice(int(height*.8), height) if bottom else slice(0,int(height*.2))
        x_band = slice(int(width*.82), width) if right else slice(0,int(width*.18))
        x_edge = max(x_range, key=lambda at: np.abs(pixels[y_band,at]-pixels[y_band,at-1]).mean())
        y_edge = max(y_range, key=lambda at: np.abs(pixels[at,x_band]-pixels[at-1,x_band]).mean())
        if (np.abs(pixels[y_band,x_edge]-pixels[y_band,x_edge-1]).mean() < 22
                or np.abs(pixels[y_edge,x_band]-pixels[y_edge-1,x_band]).mean() < 22):
            continue
        bounds = (right, bottom, round(x_edge/width, 1), round(y_edge/height, 1))
        votes[bounds] = votes.get(bounds, 0)+1
    threshold = max(3, len(samples)*.65)
    inset = None
    if votes:
        (right,bottom,x,y), count = max(votes.items(),key=lambda row:row[1])
        if count >= threshold:
            inset = (x if right else 0, y if bottom else 0, 1-x if right else x, 1-y if bottom else y)
    return inset, centers if len(centers) >= threshold else [], multiple >= 2


def shot_ranges(frames):
    """Return adjacent ranges in crop-sample coordinates."""
    size = GRID_W*GRID_H
    cuts = [0]
    for at in range(size, len(frames), size):
        before, after = frames[at-size:at], frames[at:at+size]
        if sum(abs(a-b) > 32 for a,b in zip(before,after)) > size*.66:
            cuts.append(at//size)
    cuts.append(len(frames)//size)
    return list(zip(cuts,cuts[1:]))


def contains_dense_detail(sample):
    """Screen content often keeps dense, persistent edges across the frame."""
    size = GRID_W*GRID_H
    if len(sample) < size:
        return False
    for offset in (0, (len(sample)//size//2)*size, len(sample)-size):
        frame = sample[offset:offset+size]
        for start, end in ((0, GRID_W//3), (GRID_W*2//3, GRID_W-1)):
            edges = sum(abs(frame[y*GRID_W+x]-frame[y*GRID_W+x+1]) > 38
                        for y in range(GRID_H) for x in range(start,end))
            if edges < (end-start)*GRID_H*.18:
                return False
    return True


def motion_center(previous, current):
    """Locate compact moving foreground. Reject cuts and diffuse camera motion."""
    differences = [abs(a - b) for a, b in zip(previous, current)]
    threshold = max(14, statistics.median(differences) * 2.5)
    active = [i for i, delta in enumerate(differences) if delta > threshold]
    if not 3 <= len(active) <= GRID_W * GRID_H * .28:
        return None

    # Suppress isolated noise before choosing the strongest coherent neighborhood.
    weights = {}
    for i in active:
        x, y = i % GRID_W, i // GRID_W
        cell = (x // 6, y // 4)
        weights[cell] = weights.get(cell, 0) + differences[i]

    def neighborhood(cell):
        x, y = cell
        return sum(weights.get((x + dx, y + dy), 0) for dx in (-1, 0, 1) for dy in (-1, 0, 1))

    peak = max(weights, key=neighborhood)
    concentrated = [i for i in active if abs(i % GRID_W // 6 - peak[0]) <= 1
                    and abs(i // GRID_W // 4 - peak[1]) <= 1]
    mass = sum(differences[i] for i in concentrated)
    if mass < .65 * sum(weights.values()):
        return None
    x = sum((i % GRID_W + .5) * differences[i] for i in concentrated) / (mass * GRID_W)
    y = sum((i // GRID_W + .5) * differences[i] for i in concentrated) / (mass * GRID_H)
    return x, y


def crop_path(frames):
    size = GRID_W * GRID_H
    centers = [None]
    for offset in range(size, len(frames), size):
        centers.append(motion_center(frames[offset-size:offset], frames[offset:offset+size]))
    valid = [i for i, center in enumerate(centers) if center is not None]
    if len(valid) < max(3, math.ceil(.30 * len(centers))):
        return []
    if any(right-left > SAMPLE_FPS*2 for left, right in zip(valid, valid[1:])):
        return []
    if valid[0] > SAMPLE_FPS*2 or len(centers)-1-valid[-1] > SAMPLE_FPS*2:
        return []

    path = []
    cursor = 0
    for index in range(len(centers)):
        while cursor+1 < len(valid) and valid[cursor+1] <= index:
            cursor += 1
        left = valid[cursor]
        right = valid[min(cursor+1, len(valid)-1)]
        blend = min(1, max(0, (index-left) / max(1, right-left)))
        path.append(tuple(a+(b-a)*blend for a, b in zip(centers[left], centers[right])))
    # A short symmetric window dampens jitter without introducing camera lag.
    return [tuple(statistics.mean(point[axis] for point in path[max(0, i-2):i+3])
                  for axis in (0, 1)) for i in range(len(path))]


def tracking_filter(frames, source_width, source_height, width, height, temporary, script_name="camera.txt"):
    path = crop_path(frames)
    if not path:
        return None
    crop_width = max(2, 2 * int(min(source_width, source_height * width / height) / 2))
    crop_height = max(2, 2 * int(min(source_height, source_width * height / width) / 2))

    def origin(point, extent, window):
        return 2 * round(max(0, min(extent-window, point*extent-window/2)) / 2)

    commands = []
    for i, center in enumerate(path):
        following = path[min(i+1, len(path)-1)]
        for frame in range(30 // SAMPLE_FPS):
            fraction = frame / (30 // SAMPLE_FPS)
            x, y = (a+(b-a)*fraction for a, b in zip(center, following))
            x = origin(x, source_width, crop_width)
            y = origin(y, source_height, crop_height)
            if not commands:
                initial = (x, y)
            at = i/SAMPLE_FPS + frame/30
            commands.append(f"{at:.6f} crop@subject x {x}, crop@subject y {y};")
    script = temporary / script_name
    script.write_text("\n".join(commands))
    return (f"fps=30,sendcmd=f={temporary.name}/{script_name},"
            f"crop@subject={crop_width}:{crop_height}:{initial[0]}:{initial[1]},scale={width}:{height}")
