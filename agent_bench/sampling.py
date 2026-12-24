"""Bounded, presentation-time sampling of the first real MP4 video stream."""

from bisect import bisect_left
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory


DEFAULT_FRAMES = 12
MAX_FRAMES = 32
MAX_DECODED = 18_000
PREVIEW_SIZE = 48 * 32
BAD_MEDIA = "undecodable MP4 or no video frames"


def _anchors(times, count):
    """Nearest real frames on an elapsed-time grid, including both endpoints."""
    if len(times) <= count:
        return set(range(len(times)))
    chosen = {0, len(times) - 1}
    for step in range(1, count - 1):
        target = times[-1] * step / (count - 1)
        right = bisect_left(times, target)
        chosen.add(min((right - 1, right), key=lambda i: abs(times[i] - target)))
    return chosen


def _select(times, changes, budget, sampling):
    if sampling == "uniform" or len(times) <= 2:
        return sorted(_anchors(times, budget))
    # Ignore near-static compression noise; retain a small uniform storyboard.
    if max(changes) < 0.35:
        return sorted(_anchors(times, min(6, budget)))
    if len(times) <= budget:
        return list(range(len(times)))

    chosen = _anchors(times, max(2, (budget + 1) // 2))
    threshold = max(0.35, median(changes) * 1.5)
    # Suppress nearby peaks, but keep both sides of a cut/contact. Revisit
    # peaks in rounds so a single burst cannot consume all remaining slots.
    peaks = []
    separation = min(0.5, times[-1] / budget)
    for i in sorted(range(1, len(times)), key=changes.__getitem__, reverse=True):
        if changes[i] < threshold or len(peaks) >= budget:
            break
        if all(abs(times[i] - times[j]) >= separation for j in peaks):
            peaks.append(i)
    if not peaks:
        return sorted(_anchors(times, budget))
    for offset in (0, -1, 1):
        for peak in peaks:
            if len(chosen) == budget:
                return sorted(chosen)
            if peak + offset < len(times):
                chosen.add(peak + offset)
    # Fill the largest gaps first when peaks coincide with anchors.
    remaining = _anchors(times, budget) - chosen
    while remaining and len(chosen) < budget:
        i = max(remaining, key=lambda k: (min(abs(times[k] - times[j]) for j in chosen), -k))
        chosen.add(i)
        remaining.remove(i)
    return sorted(chosen)


def _decode(video, tmp, filters, limit, output):
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-threads", "2",
        "-filter_threads", "1", "-max_pixels", "16777216", "-protocol_whitelist", "file",
        "-f", "mov", "-i", str(video), "-map", "0:V:0", "-map_metadata", "-1", "-an",
        "-vf", filters, "-vsync", "0", "-frames:v", str(limit), "-threads", "1", *output,
    ]
    try:
        subprocess.run(cmd, cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("MP4 decode exceeded 60 seconds") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError(BAD_MEDIA) from exc


def _preview(video, tmp, adaptive):
    # Record integer microsecond PTS *in the same filter chain* as the pixels.
    # Neither container duration nor average FPS identifies the last VFR frame.
    _decode(video, tmp, "scale=48:32,format=gray,settb=AVTB,metadata=mode=add:key=bench:value=1,"
            "metadata=mode=print:key=bench:file=pts.txt", MAX_DECODED + 1,
            ["-f", "rawvideo", "gray.raw"])
    times, indices, changes = [], [], []
    previous = None
    with (tmp / "gray.raw").open("rb") as pixels, (tmp / "pts.txt").open() as stamps:
        for index, line in enumerate(line for line in stamps if line.startswith("frame:")):
            if index >= MAX_DECODED:
                raise ValueError(f"MP4 exceeds {MAX_DECODED} decoded frames")
            frame = pixels.read(PREVIEW_SIZE)
            if len(frame) != PREVIEW_SIZE:
                raise ValueError(BAD_MEDIA)
            pts = int(line.split()[1].split(":")[1])
            if not times:
                origin = pts
            t = (pts - origin) / 1_000_000
            if times and t < times[-1]:
                raise ValueError("non-monotonic video timestamps")
            if times and t == times[-1]:
                continue
            diff = 0
            if adaptive and previous is not None:
                diff = sum(abs(a - b) for a, b in zip(previous, frame)) / PREVIEW_SIZE
            previous = frame
            changes.append(diff)
            indices.append(index)
            times.append(t)
        if not times or pixels.read(1):
            raise ValueError(BAD_MEDIA)
    return times, indices, changes


def sample_frames(video, workdir, max_frames=DEFAULT_FRAMES, sampling="adaptive"):
    """Return ordered (elapsed seconds, JPEG bytes) pairs, never padded."""
    if not 2 <= max_frames <= MAX_FRAMES or sampling not in ("adaptive", "uniform"):
        raise ValueError("invalid frame budget or sampling mode")
    if not video.is_file() or not video.stat().st_size:
        raise ValueError("missing or empty MP4")
    if video.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("MP4 exceeds 128 MiB")
    video = video.resolve()
    with TemporaryDirectory(prefix="frames-", dir=workdir) as folder:
        tmp = Path(folder)
        times, indices, changes = _preview(video, tmp, sampling == "adaptive")
        chosen = _select(times, changes, max_frames, sampling)
        select = "+".join(fr"eq(n\,{indices[i]})" for i in chosen)
        _decode(video, tmp, f"select={select},scale=512:512:force_original_aspect_ratio=decrease",
                len(chosen), ["%03d.jpg"])
        images = sorted(tmp.glob("*.jpg"))
        if len(images) != len(chosen) or any(not image.stat().st_size for image in images):
            raise ValueError(BAD_MEDIA)
        return [(times[i], image.read_bytes()) for i, image in zip(chosen, images)]
