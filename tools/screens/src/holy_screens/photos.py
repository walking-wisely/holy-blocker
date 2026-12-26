"""The committed photo list: selection from COCO val2017 and verified download."""

import hashlib
import json
import re
import urllib.request
import zipfile
from pathlib import Path

LIST_PATH = Path(__file__).with_name("photos.json")
REJECTED_PATH = Path(__file__).with_name("rejected.json")
CACHE = Path.home() / ".cache" / "holy-screens" / "photos"

# cocodataset.org/#download; the path-style S3 URL is the one that serves TLS.
BASE_URL = "https://s3.amazonaws.com/images.cocodataset.org/val2017/"
PERSON_CATEGORY = 1
# `licenses` table of instances_val2017.json: CC BY, CC BY-SA, no known copyright
# restrictions, United States Government Work.
LICENCES = {4, 5, 7, 8}
MIN_SIDE = 300

PERSON_WORDS = re.compile(
    r"\b(person|people|man|men|woman|women|boy|boys|girl|girls|child|children|kid|kids|baby|"
    r"babies|toddler|infant|guy|guys|lady|ladies|someone|somebody|human|he|she|his|her|hers|"
    r"hand|hands|player|players|rider|riders|surfer|skier|crowd|family|couple|bride|groom|"
    r"chef|officer|worker|workers|passenger|passengers|student|students|adult|adults|"
    r"skateboarder|snowboarder|pedestrian|pedestrians)\b",
    re.IGNORECASE,
)


def select(images, instances, keypoints, captions, rejected=()) -> list[dict]:
    """Images with no person box, keypoints or caption mention, under a permitted licence.

    COCO does not annotate every person, so this is a filter and not a guarantee.
    """
    people = {a["image_id"] for a in instances if a["category_id"] == PERSON_CATEGORY}
    people |= {a["image_id"] for a in keypoints}
    people |= {a["image_id"] for a in captions if PERSON_WORDS.search(a["caption"])}
    excluded = people | set(rejected)
    return sorted(
        (
            i
            for i in images
            if i["id"] not in excluded
            and i["license"] in LICENCES
            and min(i["width"], i["height"]) >= MIN_SIDE
        ),
        key=lambda i: i["id"],
    )


def download(url: str, attempts: int = 4) -> bytes:
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except OSError:
            if attempt == attempts:
                raise


def fetch(entry: dict, directory: Path, get=download) -> Path:
    name = entry["file_name"]
    if Path(name).name != name or name.startswith("."):
        raise ValueError(f"bad file name {name!r}")
    path = directory / name
    if path.exists() and _digest(path.read_bytes()) == entry["sha256"]:
        return path
    data = get(BASE_URL + name)
    if _digest(data) != entry["sha256"]:
        raise ValueError(f"{name}: hash mismatch")
    directory.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    partial.write_bytes(data)
    partial.replace(path)
    return path


def load_list() -> list[dict]:
    return json.loads(LIST_PATH.read_text())["photos"]


def build_list(annotations: Path, count: int, seed: int, directory: Path = CACHE) -> int:
    with zipfile.ZipFile(annotations) as archive:

        def read(name):
            return json.loads(archive.read(f"annotations/{name}_val2017.json"))

        instances, keypoints, captions = (
            read("instances"),
            read("person_keypoints"),
            read("captions"),
        )
    rejected = json.loads(REJECTED_PATH.read_text())["image_ids"]
    pool = select(
        instances["images"],
        instances["annotations"],
        keypoints["annotations"],
        captions["annotations"],
        rejected,
    )
    # Ranked by a per-image hash, so rejecting a photo only brings in the next one.
    pool.sort(key=lambda i: _digest(f"{seed}:{i['id']}".encode()))
    entries = []
    for image in pool[:count]:
        name = Path(image["file_name"]).name
        cached = directory / name
        data = cached.read_bytes() if cached.exists() else download(BASE_URL + name)
        entry = {"id": image["id"], "file_name": name, "license": image["license"]}
        entry["sha256"] = _digest(data)
        fetch(entry, directory, lambda url, data=data: data)
        entries.append(entry)
    entries.sort(key=lambda e: e["id"])
    LIST_PATH.write_text(json.dumps({"photos": entries}, indent=2) + "\n")
    return len(pool)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
