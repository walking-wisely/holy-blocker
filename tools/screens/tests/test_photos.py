import hashlib

import pytest

from holy_screens.photos import fetch, select


def image(image_id, licence=4, width=640, height=480):
    return {
        "id": image_id,
        "file_name": f"{image_id:012}.jpg",
        "license": licence,
        "width": width,
        "height": height,
    }


def test_select_drops_people_by_box_keypoints_or_caption_and_filters_licence_and_size():
    images = [image(i) for i in range(1, 6)] + [image(6, licence=1), image(7, width=100)]
    instances = [{"image_id": 1, "category_id": 1}, {"image_id": 4, "category_id": 18}]
    keypoints = [{"image_id": 2, "category_id": 1}]
    captions = [
        {"image_id": 3, "caption": "A woman's hat on a table."},
        {"image_id": 4, "caption": "A dog by a mantle."},
    ]
    chosen = select(images, instances, keypoints, captions, rejected=[5])
    assert [i["id"] for i in chosen] == [4]


def test_fetch_stores_a_verified_file_once(tmp_path):
    calls = []

    def get(url):
        calls.append(url)
        return b"jpeg"

    entry = {"file_name": "a.jpg", "sha256": hashlib.sha256(b"jpeg").hexdigest()}
    path = fetch(entry, tmp_path, get)
    assert path.read_bytes() == b"jpeg"
    assert fetch(entry, tmp_path, get) == path
    assert len(calls) == 1


def test_fetch_rejects_a_hash_mismatch_and_keeps_nothing(tmp_path):
    entry = {"file_name": "a.jpg", "sha256": "0" * 64}
    with pytest.raises(ValueError):
        fetch(entry, tmp_path, lambda url: b"other")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["../a.jpg", "a/b.jpg", ".hidden"])
def test_fetch_rejects_names_that_leave_the_directory(tmp_path, name):
    with pytest.raises(ValueError):
        fetch({"file_name": name, "sha256": "0" * 64}, tmp_path, lambda url: b"")
