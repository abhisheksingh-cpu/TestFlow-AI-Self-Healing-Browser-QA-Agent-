from PIL import Image
from app.visual_regression import compare_png

def test_identical_images_match(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    Image.new("RGB", (8, 8), "white").save(a); Image.new("RGB", (8, 8), "white").save(b)
    assert compare_png(a, b)["match"] is True

def test_changed_image_fails(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    Image.new("RGB", (10, 10), "white").save(a); Image.new("RGB", (10, 10), "black").save(b)
    result = compare_png(a, b)
    assert result["match"] is False and result["changed_percent"] == 100.0

def test_dimensions_must_match(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    Image.new("RGB", (8, 8), "white").save(a); Image.new("RGB", (9, 8), "white").save(b)
    assert compare_png(a, b)["reason"] == "dimension_mismatch"
