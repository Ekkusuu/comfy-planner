"""A Gallery folder as one ZIP: its pictures in order, named by position and label (01_hair_back.png)."""
import re
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import quote

from app.config import Config

UNSAFE = re.compile(r"[^A-Za-z0-9._ -]+")


def entry_name(position: int, width: int, image: dict) -> str:
    """"01_hair_back.png": the position in the folder, then the label of the picture (a tool's layer) or its number in its job."""
    name = UNSAFE.sub("_", image.get("label") or f"image_{image['idx']}").strip("._ ") or f"image_{image['idx']}"
    return f"{position:0{width}d}_{name}.png"


def zip_images(config: Config, images: list[dict]):
    """The finished pictures of a folder, already in order, as a ZIP in a temporary file (rewound, to be read and closed by the
    caller). PNG is compressed already, so the files are stored as they are. Pictures whose file is gone are left out.
    Blocking: call it from a thread."""
    files = [(i, config.images_dir / i["file_path"]) for i in images if i["file_path"]]
    files = [(i, path) for i, path in files if path.is_file()]
    width = max(2, len(str(len(files))))
    out = tempfile.SpooledTemporaryFile(max_size=64 * 2**20)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        for n, (image, path) in enumerate(files, 1):
            archive.write(path, entry_name(n, width, image))
    out.seek(0)
    return out


def disposition(title: str) -> str:
    """The Content-Disposition of the download: the folder's title as the file name, as plain letters for old clients and in full for the rest."""
    full = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", title).strip(". ")[:80] or "images"
    plain = UNSAFE.sub("_", full).strip("._ ") or "images"
    return f"attachment; filename=\"{plain}.zip\"; filename*=UTF-8''{quote(full)}.zip"
