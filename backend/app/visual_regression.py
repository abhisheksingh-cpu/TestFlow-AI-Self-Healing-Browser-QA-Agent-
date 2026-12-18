"""Deterministic PNG comparison helper."""
from PIL import Image, ImageChops

def compare_png(baseline_path, actual_path, pixel_tolerance: int = 12) -> dict:
    with Image.open(baseline_path) as expected_source, Image.open(actual_path) as actual_source:
        expected, actual = expected_source.convert("RGB"), actual_source.convert("RGB")
        if expected.size != actual.size:
            return {"match": False, "reason": "dimension_mismatch", "changed_percent": 100.0}
        diff = ImageChops.difference(expected, actual).convert("L")
        changed = sum(1 for pixel in diff.getdata() if pixel > pixel_tolerance)
        total = expected.width * expected.height
        percent = round(changed / total * 100, 3) if total else 0.0
        return {"match": percent <= 0.5, "reason": "pixel_difference", "changed_percent": percent, "threshold_percent": 0.5}
