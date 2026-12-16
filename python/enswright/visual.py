"""Optional deterministic pixel comparisons with explicit masks and thresholds."""
from pathlib import Path


def compare_images(expected, actual, *, threshold=16, max_changed_ratio=.01, masks=(), output=None):
    from PIL import Image, ImageChops, ImageDraw
    if not 0 <= threshold <= 255 or not 0 <= max_changed_ratio <= 1: raise ValueError("Invalid visual thresholds")
    with Image.open(expected) as source: a = source.convert("RGB")
    with Image.open(actual) as source: b = source.convert("RGB")
    if a.size != b.size: return {"passed": False, "reason": "dimensions", "expected": a.size, "actual": b.size}
    delta = ImageChops.difference(a, b)
    for rectangle in masks: ImageDraw.Draw(delta).rectangle(rectangle, fill=(0, 0, 0))
    changed = delta.convert("RGB").point(lambda channel: 255 if channel > threshold else 0)
    pixels = changed.get_flattened_data() if hasattr(changed, "get_flattened_data") else changed.getdata()
    count = sum(any(channel for channel in pixel) for pixel in pixels)
    ratio = count / (a.width * a.height)
    if output: delta.save(output)
    return {"schema": "enswright.visual/v1", "passed": ratio <= max_changed_ratio, "changed_pixels": count,
        "changed_ratio": ratio, "threshold": threshold, "max_changed_ratio": max_changed_ratio,
        "difference_bbox": changed.getbbox(), "diff": str(Path(output).resolve()) if output else None,
        "limits": ["Pixel comparison, not semantic design judgment", "Mask dynamic regions or use a fixed camera/UI scene"]}
