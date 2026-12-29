"""Screen capture with mss, sized to fit the model's image limits."""

from __future__ import annotations

import io
import threading

from .backends import Shot
from .sizing import BUDGETS, ImageBudget, Mapping, resized_size

_local = threading.local()


def _grabber():
    # mss handles are tied to the thread that created them.
    if not hasattr(_local, "sct"):
        import mss

        _local.sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
    return _local.sct


class Screen:
    def __init__(self, budget: str | ImageBudget = "fast", monitor: int = 1, quality: int = 72):
        self.budget = BUDGETS.get(budget, BUDGETS["fast"]) if isinstance(budget, str) else budget
        self.monitor = monitor
        self.quality = quality
        self.mapping: Mapping | None = None

    def _monitor(self) -> dict:
        monitors = _grabber().monitors
        index = self.monitor if self.monitor < len(monitors) else 1
        return monitors[index]

    def _encode(self, raw, size: tuple[int, int]) -> Shot:
        from PIL import Image

        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        if image.size != size:
            image = image.resize(size, Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=self.quality)
        return Shot(buf.getvalue(), "image/jpeg", size[0], size[1])

    def capture(self) -> Shot:
        """Capture the whole display. Updates ``mapping`` for coordinate conversion."""
        mon = self._monitor()
        raw = _grabber().grab(mon)
        size = resized_size(raw.size[0], raw.size[1], self.budget)
        shot = self._encode(raw, size)
        self.mapping = Mapping(mon["left"], mon["top"], mon["width"], mon["height"], size[0], size[1])
        return shot

    def zoom(self, region: list[float]) -> Shot:
        """Capture a region (in screenshot pixels) at full resolution."""
        if self.mapping is None:
            self.capture()
        m = self.mapping
        assert m is not None
        if len(region) != 4:
            raise ValueError("region must be [x0, y0, x1, y1]")
        x0, y0, x1, y1 = (float(v) for v in region)
        if x1 <= x0 or y1 <= y0 or not (m.contains(x0, y0) and m.contains(x1, y1)):
            raise ValueError(f"region {region} is outside the {m.shot_width}x{m.shot_height} screenshot")
        left, top = m.to_screen(x0, y0)
        right, bottom = m.to_screen(x1, y1)
        rect = {"left": left, "top": top, "width": max(right - left, 1), "height": max(bottom - top, 1)}
        raw = _grabber().grab(rect)
        # Fit inside the usual screenshot dimensions, aspect preserved.
        scale = min(m.shot_width / raw.size[0], m.shot_height / raw.size[1])
        size = (max(round(raw.size[0] * scale), 1), max(round(raw.size[1] * scale), 1))
        size = resized_size(size[0], size[1], self.budget)
        return self._encode(raw, size)


def looks_blank(shot: Shot) -> bool:
    """True when a capture is a single flat colour: the usual sign of a missing screen-recording permission."""
    from PIL import Image, ImageStat

    image = Image.open(io.BytesIO(shot.data)).convert("L").resize((64, 64))
    return ImageStat.Stat(image).stddev[0] < 1.0
