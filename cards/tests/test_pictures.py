"""No picture in the repo may hold metadata, such as where a photo was taken.

The repo is public. This looks at every file git tracks, and every new one it
would let you add, so it fails before a bad picture is committed.
"""

import io
import subprocess

import pytest
from django.conf import settings
from PIL import Image, PngImagePlugin

PICTURE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif"}
PICTURE_SUFFIXES |= {".tif", ".tiff", ".bmp", ".avif", ".dng", ".svg", ".pdf"}
JPEG_START, PNG_START = b"\xff\xd8", b"\x89PNG\r\n\x1a\n"
# The parts a JPEG or PNG needs to be drawn. Anything else counts as metadata,
# including a colour profile.
JPEG_PARTS = {*range(0xC0, 0xD0), 0xDB, 0xDD}  # the tables and the frame
PNG_PARTS = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS"}


def jpeg_metadata(data):
    """What a JPEG holds besides its picture, as a list of names."""
    found, at = [], 2
    while data[at + 1] != 0xDA:  # up to the start of the picture itself
        marker = data[at + 1]
        length = int.from_bytes(data[at + 2 : at + 4], "big")
        # A plain 16 byte JFIF header is how a JPEG starts. A longer one holds a
        # thumbnail.
        plain_header = marker == 0xE0 and length == 16
        if marker not in JPEG_PARTS and not plain_header:
            found.append(f"segment FF{marker:02X}")
        at += 2 + length
    # Inside the picture FF D9 can only mean the end. Phones add more pictures,
    # and video, after it.
    if data.find(b"\xff\xd9", at) != len(data) - 2:
        found.append("data after the picture")
    return found


def png_metadata(data):
    found, at = [], len(PNG_START)
    while at < len(data):
        length = int.from_bytes(data[at : at + 4], "big")
        name = data[at + 4 : at + 8]
        if name not in PNG_PARTS:
            found.append(f"chunk {name.decode('latin-1')}")
        at += 12 + length
        if name == b"IEND":
            break
    if at != len(data):
        found.append("data after the picture")
    return found


def metadata_in(data):
    if data.startswith(JPEG_START):
        return jpeg_metadata(data)
    if data.startswith(PNG_START):
        return png_metadata(data)
    return ["a format this test can't check"]


def repo_pictures():
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=settings.BASE_DIR,
        capture_output=True,
        check=True,
    )
    for name in listed.stdout.decode().split("\0"):
        path = settings.BASE_DIR / name
        if not name or not path.is_file():
            continue
        with open(path, "rb") as file:
            start = file.read(len(PNG_START))
        # By its first bytes too, in case a picture has some other name.
        if (
            path.suffix.lower() in PICTURE_SUFFIXES
            or start.startswith(JPEG_START)
            or start == PNG_START
        ):
            yield name, path


def test_no_picture_in_the_repo_holds_metadata():
    pictures = dict(repo_pictures())

    assert "cards/sample_photos/zamazenta_front.jpg" in pictures
    assert "cards/sample_photos/zamazenta_back.jpg" in pictures
    found = {name: metadata_in(path.read_bytes()) for name, path in pictures.items()}
    assert {name: held for name, held in found.items() if held} == {}


def saved(fmt="JPEG", **options):
    out = io.BytesIO()
    Image.new("RGB", (40, 60), "red").save(out, fmt, **options)
    return out.getvalue()


def exif_with_a_location():
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (40.0, 0.0, 0.0)}  # GPS
    return exif


def png_text():
    info = PngImagePlugin.PngInfo()
    info.add_text("Location", "home")
    return info


@pytest.mark.parametrize(
    "data",
    [
        saved(exif=exif_with_a_location()),
        saved(comment=b"home"),
        saved(icc_profile=b"a profile"),
        saved(xmp=b"<x:xmpmeta/>"),
        saved() + saved(),  # a second picture, as in an iPhone's MPO
        saved("PNG", pnginfo=png_text()),
        saved("PNG", exif=exif_with_a_location()),
        saved("PNG") + b"home",
        saved("WEBP"),
    ],
)
def test_the_check_catches_metadata(data):
    assert metadata_in(data)


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_the_check_passes_a_bare_picture(fmt):
    assert metadata_in(saved(fmt)) == []
