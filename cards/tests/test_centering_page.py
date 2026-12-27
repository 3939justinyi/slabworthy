"""The centering check page: uploads, refusals, limits and who can see what."""

import base64
import io
import os
import re
import sys
import tempfile
import uuid

import numpy as np
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from cards import centering, photo_check, photo_rules
from cards.models import CenteringCheck

from .test_centering import (
    FRAME_GREEN,
    YELLOW,
    draw_card,
    draw_full_art,
    jpeg,
    photograph,
)
from .test_queries import add


def card_photo(borders_mm):
    """A measurable photo of a card with these left, right, top, bottom borders."""
    return photograph(draw_card(YELLOW, FRAME_GREEN, borders_mm), angle=3)


@pytest.fixture(scope="module")
def front():
    return card_photo((4.0, 2.0, 3.0, 3.0))  # 66.7 / 33.3 left to right


@pytest.fixture(scope="module")
def back():
    return card_photo((3.0, 3.0, 2.0, 4.0))  # 33.3 / 66.7 top to bottom


@pytest.fixture
def user(client, django_user_model):
    user = django_user_model.objects.create_user(username="ash")
    client.force_login(user)
    return user


@pytest.fixture
def item(user):
    return add(user, "Pikachu")


def blank(width=600, height=800, fmt="JPEG"):
    out = io.BytesIO()
    Image.new("RGB", (width, height), (25, 25, 25)).save(out, fmt)
    return out.getvalue()


def upload(client, item, side, photo, visit, name="IMG_0001.jpg"):
    data = {"visit": str(visit)}
    if photo is not None:
        data["photo"] = SimpleUploadedFile(name, photo, content_type="image/jpeg")
    url = reverse("centering_side", args=[item.pk, side])
    return client.post(url, data, headers={"HX-Request": "true"})


def assert_refused(response, reason):
    """Shown on the page (HTMX only displays a 200) and nothing is saved."""
    assert response.status_code == 200
    assert reason in response.context["result"].refusal
    assert response.context["result"].found is None
    assert not CenteringCheck.objects.exists()


def test_page_shows_the_rules_and_an_input_for_each_side(client, item):
    page = client.get(reverse("centering", args=[item.pk])).content.decode()

    for rule in photo_rules.PHOTO_RULES:
        assert rule in page
    for side in ("front", "back"):
        assert reverse("centering_side", args=[item.pk, side]) in page
        assert f"Uploading and checking the {side}" in page
    # Asking for JPEG is what makes an iPhone convert HEIC. No "capture", which
    # would take away the choice of the photo library.
    assert len(re.findall(r'type="file" name="photo"[^>]*accept="image/jpeg"', page)) == 2
    assert "capture" not in page
    assert page.count('hx-encoding="multipart/form-data"') == 2
    assert not CenteringCheck.objects.exists()


def test_the_rules_come_from_one_place(client, item, monkeypatch):
    monkeypatch.setattr(photo_rules, "PHOTO_RULES", ("Use a black mat.",))

    page = client.get(reverse("centering", args=[item.pk])).content.decode()

    assert "Use a black mat." in page
    assert "white paper" not in page


def test_front_and_back_are_shown_and_saved_in_one_row(client, item, front, back):
    visit = uuid.uuid4()

    first = upload(client, item, "front", front, visit)
    second = upload(client, item, "back", back, visit)

    for response, side in ((first, "front"), (second, "back")):
        page = response.content.decode()
        assert f"{side.capitalize()}, left to right" in page
        assert f"{side.capitalize()}, top to bottom" in page
        assert 'src="data:image/jpeg;base64,' in page
        assert "<html" not in page
    check = CenteringCheck.objects.get()
    assert check.item == item
    assert check.checked_at is not None
    assert check.front_left == pytest.approx(4.0, abs=0.15)
    assert check.front_right == pytest.approx(2.0, abs=0.15)
    assert check.front_left_right == pytest.approx(66.7, abs=1)
    assert check.front_top_bottom == pytest.approx(50, abs=1)
    assert check.back_top == pytest.approx(2.0, abs=0.15)
    assert check.back_top_bottom == pytest.approx(66.7, abs=1)


@pytest.mark.parametrize("side", ["front", "back"])
def test_the_check_is_told_which_side_it_is_looking_at(
    client, item, front, monkeypatch, side
):
    told = []

    def check(photo_bytes, side):
        told.append(side)
        return photo_check.Result(refusal="Not this time.")

    monkeypatch.setattr(photo_check, "check", check)

    upload(client, item, side, front, uuid.uuid4())

    assert told == [side]


def test_ratios_name_left_and_top_first(client, item, front, back):
    visit = uuid.uuid4()

    first = upload(client, item, "front", front, visit).context["saved"]
    second = upload(client, item, "back", back, visit).context["saved"]

    assert float(first.left_to_right.split(" / ")[0]) == pytest.approx(66.7, abs=1)
    assert float(second.top_to_bottom.split(" / ")[0]) == pytest.approx(33.3, abs=1)


def test_the_picture_sent_back_has_the_lines_on_it(front):
    result = photo_check.check(front, "front")

    data = result.picture.removeprefix("data:image/jpeg;base64,")
    pixels = np.asarray(Image.open(io.BytesIO(base64.b64decode(data))))
    red, green, blue = (pixels[..., i].astype(int) for i in range(3))
    assert ((green > 150) & (red < 90) & (blue < 90)).sum() > 1000  # outline
    assert ((red > 200) & (green < 70) & (blue < 70)).sum() > 1000  # borders


def test_an_iphone_multi_picture_jpeg_is_accepted(client, item, front):
    image = Image.open(io.BytesIO(front))
    out = io.BytesIO()
    image.save(out, "MPO", save_all=True, append_images=[image.resize((100, 100))])
    assert Image.open(io.BytesIO(out.getvalue())).format == "MPO"

    upload(client, item, "front", out.getvalue(), uuid.uuid4())

    assert CenteringCheck.objects.get().front_left is not None


def heic_header():
    return b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + bytes(100)


@pytest.mark.parametrize(
    "photo, name",
    [
        pytest.param(blank(fmt="PNG"), "a.png", id="png"),
        pytest.param(blank(fmt="WEBP"), "a.webp", id="webp"),
        pytest.param(heic_header(), "a.heic", id="heic"),
        pytest.param(b"not a picture", "a.jpg", id="text-named-jpg"),
    ],
)
def test_refuses_anything_but_jpeg(client, item, photo, name):
    response = upload(client, item, "front", photo, uuid.uuid4(), name=name)

    assert_refused(response, "Only JPEG photos can be checked")


def test_refuses_no_file(client, item):
    response = upload(client, item, "front", None, uuid.uuid4())

    assert_refused(response, "Choose a photo first.")


def test_refuses_an_empty_file(client, item):
    response = upload(client, item, "front", b"", uuid.uuid4())

    assert_refused(response, "empty")


def test_refuses_a_cut_off_jpeg(client, item, front):
    response = upload(client, item, "front", front[: len(front) // 2], uuid.uuid4())

    assert_refused(response, "isn't a photo that can be read")


@pytest.mark.parametrize(
    "make_photo, reason",
    [
        pytest.param(lambda: blank(), "No card found", id="no-card"),
        pytest.param(
            lambda: photograph(
                draw_card(YELLOW, FRAME_GREEN, (3, 3, 3, 3), size_mm=(80, 80)),
                angle=10,
            ),
            "shape of a card",
            id="not-card-shaped",
        ),
        pytest.param(
            lambda: photograph(draw_full_art(), angle=-7),
            "border",
            id="no-border",
        ),
    ],
)
def test_shows_why_the_check_refused_a_photo(client, item, make_photo, reason):
    response = upload(client, item, "front", make_photo(), uuid.uuid4())

    assert_refused(response, reason)
    # The photo still comes back, to help see what went wrong.
    assert 'src="data:image/jpeg;base64,' in response.content.decode()


def test_retaking_the_refused_side_keeps_the_other(client, item, front, back):
    visit = uuid.uuid4()
    upload(client, item, "front", front, visit)
    saved_front = CenteringCheck.objects.values().get()

    refused = upload(client, item, "back", blank(), visit)

    page = refused.content.decode()
    assert "No card found" in page
    assert "Take or choose the back photo again" in page
    assert CenteringCheck.objects.values().get() == saved_front

    upload(client, item, "back", back, visit)

    check = CenteringCheck.objects.values().get()
    assert check["back_top_bottom"] == pytest.approx(66.7, abs=1)
    for field, value in saved_front.items():
        if not field.startswith("back_"):
            assert check[field] == value, field


def test_a_refused_retake_leaves_the_earlier_result(client, item, front):
    visit = uuid.uuid4()
    upload(client, item, "front", front, visit)
    before = CenteringCheck.objects.values().get()

    response = upload(client, item, "front", blank(), visit)

    page = response.content.decode()
    said = " ".join(page.split())
    assert "Your earlier front result is still saved: left 4.0, right 2.0," in said
    assert "Front, left to right" in page  # its rulers stay under the photos
    assert CenteringCheck.objects.values().get() == before


def test_a_new_visit_is_a_new_check(client, item, front):
    upload(client, item, "front", front, uuid.uuid4())
    upload(client, item, "front", front, uuid.uuid4())

    assert CenteringCheck.objects.count() == 2


def test_refuses_a_file_over_the_size_limit(client, item, front, monkeypatch):
    monkeypatch.setattr(photo_rules, "MAX_PHOTO_MB", 1)

    response = upload(client, item, "front", front + bytes(1024 * 1024), uuid.uuid4())

    assert_refused(response, "too large. The limit is 1 MB")


def test_refuses_a_request_too_big_to_hold_in_memory(client, item, front, settings):
    settings.FILE_UPLOAD_MAX_MEMORY_SIZE = 100_000

    response = upload(client, item, "front", front + bytes(200_000), uuid.uuid4())

    assert_refused(response, "too large")


def test_the_request_limit_leaves_room_for_the_largest_photo(settings):
    spare = settings.FILE_UPLOAD_MAX_MEMORY_SIZE
    assert spare > photo_rules.MAX_PHOTO_MB * 1024 * 1024 + 100_000


def test_refuses_too_many_pixels_without_decoding(client, item, monkeypatch):
    monkeypatch.setattr(photo_rules, "MAX_MEGAPIXELS", 1)
    monkeypatch.setattr(photo_check, "check", pytest.fail)

    response = upload(client, item, "front", blank(1100, 1000), uuid.uuid4())

    assert_refused(response, "more than 1 megapixels")


def test_refuses_a_decompression_bomb(client, item, monkeypatch):
    # Pillow refuses to open anything over twice this.
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)

    response = upload(client, item, "front", blank(), uuid.uuid4())

    assert_refused(response, "megapixels")


def test_refuses_a_long_thin_picture(client, item, monkeypatch):
    # Resized to the working width this would be 1200 by 2.4 million pixels.
    monkeypatch.setattr(photo_check, "check", pytest.fail)

    response = upload(client, item, "front", blank(10, 20_000), uuid.uuid4())

    assert_refused(response, "too long and narrow")


class DiskWrites:
    """Records every file opened for writing, using Python's audit events.

    A hook can't be removed once added, so one is shared and switched on and off.
    Temporary files are opened through os.open, which this sees too.
    """

    def __init__(self):
        self.paths = None
        sys.addaudithook(self._hook)

    def _hook(self, event, args):
        if self.paths is None or event != "open":
            return
        path, _, flags = args
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            self.paths.append(path)

    def during(self, action):
        self.paths = []
        try:
            result = action()
        finally:
            paths, self.paths = self.paths, None
        return result, paths


disk_writes = DiskWrites()


@pytest.mark.parametrize("extra", [0, 3_000_000], ids=["small", "over-2.5-MB"])
def test_uploading_writes_nothing_to_disk(client, item, front, extra):
    # Bytes after a JPEG's end are ignored, so this is a valid bigger photo.
    photo = front + bytes(extra)

    response, written = disk_writes.during(
        lambda: upload(client, item, "front", photo, uuid.uuid4())
    )

    assert response.context["result"].found is not None
    assert written == []


def test_the_disk_write_recorder_does_see_writes(client, item, front, settings):
    """With Django's default handlers a big upload goes to a temporary file."""
    settings.FILE_UPLOAD_HANDLERS = [
        "django.core.files.uploadhandler.MemoryFileUploadHandler",
        "django.core.files.uploadhandler.TemporaryFileUploadHandler",
    ]
    settings.FILE_UPLOAD_MAX_MEMORY_SIZE = 2_621_440

    _, written = disk_writes.during(
        lambda: upload(client, item, "front", front + bytes(3_000_000), uuid.uuid4())
    )

    assert any(str(path).startswith(tempfile.gettempdir()) for path in written)


@pytest.fixture
def stranger_item(django_user_model):
    return add(django_user_model.objects.create_user(username="gary"), "Eevee")


def test_nobody_else_can_open_or_check_a_card(client, user, stranger_item, front):
    page = client.get(reverse("centering", args=[stranger_item.pk]))
    response = upload(client, stranger_item, "front", front, uuid.uuid4())

    assert page.status_code == 404
    assert response.status_code == 404
    assert not CenteringCheck.objects.exists()


def test_a_visit_id_does_not_reach_another_users_result(
    client, item, stranger_item, front
):
    visit = uuid.uuid4()
    theirs = CenteringCheck.objects.create(
        item=stranger_item, visit=visit, front_left=1.7, front_right=4.3,
        front_top=3, front_bottom=3,
    )

    # A refusal shows whatever is saved for the side.
    response = upload(client, item, "front", blank(), visit)

    assert response.context["saved"] is None
    assert "1.7" not in response.content.decode()

    upload(client, item, "front", front, visit)

    theirs.refresh_from_db()
    assert theirs.front_left == 1.7
    assert CenteringCheck.objects.get(item=item).visit == visit


def test_logged_out_visitors_are_sent_to_log_in(client, stranger_item, front):
    page = client.get(reverse("centering", args=[stranger_item.pk]))
    response = upload(client, stranger_item, "front", front, uuid.uuid4())

    for r in (page, response):
        assert r.status_code == 302
        assert r.url.startswith(reverse("login"))
    assert not CenteringCheck.objects.exists()


def test_bad_requests_are_turned_away(client, item, front):
    side_url = reverse("centering_side", args=[item.pk, "front"])

    assert client.get(side_url).status_code == 405
    assert upload(client, item, "edge", front, uuid.uuid4()).status_code == 404
    assert upload(client, item, "front", front, "not-a-uuid").status_code == 400
    assert not CenteringCheck.objects.exists()


def test_merging_two_rows_keeps_their_checks(client, user, front):
    near_mint = add(user, "Pikachu")
    played = add(user, "Pikachu", condition="LP")
    upload(client, played, "front", front, uuid.uuid4())

    client.post(
        reverse("item", args=[played.pk]),
        {"quantity": 1, "condition": "NM", "notes": ""},
    )

    assert CenteringCheck.objects.get().item == near_mint


def test_a_response_replaces_the_side_with_an_empty_input(client, item, front):
    """The dropped connection error relies on this: a photo still chosen after
    the upload has stopped means it failed."""
    for photo in (front, blank()):
        page = upload(client, item, "front", photo, uuid.uuid4()).content.decode()

        assert '<section id="side-front" class="side">' in page
        assert 'hx-target="#side-front"' in page
        assert 'hx-swap="outerHTML"' in page
        assert re.search(r'type="file" name="photo"[^>]* required>', page)
        assert "The upload didn't finish" in page
        assert 'type="submit">Try again' in page


def test_the_page_has_its_own_header_and_no_way_around_the_site(client, item):
    page = client.get(reverse("centering", args=[item.pk])).content.decode()

    back = f'href="{reverse("item", args=[item.pk])}?next=%2Fcollection%2F"'
    assert f'class="back" {back} aria-label="Back to Pikachu"' in page
    assert "<h1>Pikachu</h1>" in page
    assert 'class="container site-header"' not in page
    assert 'class="site-nav"' not in page and "has-bar" not in page


def test_a_demo_gets_no_notice_on_this_page(client, django_user_model):
    demo = django_user_model.objects.create_user(username="demo:abc")
    client.force_login(demo)
    item = add(demo, "Pikachu")

    page = client.get(reverse("centering", args=[item.pk])).content.decode()

    assert "demo account" not in page
    assert "demo account" in client.get(reverse("item", args=[item.pk])).content.decode()


@pytest.mark.parametrize(
    "checks, opened",
    [([], True), ([True], True), ([False], False)],
    ids=["none", "only-sample-ones", "one-of-their-own"],
)
def test_the_rules_start_open_only_the_first_time(client, user, item, checks, opened):
    other = add(user, "Eevee")  # a check on any card counts
    for is_sample in checks:
        CenteringCheck.objects.create(item=other, visit=uuid.uuid4(), is_sample=is_sample)

    page = client.get(reverse("centering", args=[item.pk])).content.decode()

    assert ('<details class="fold rules" open>' in page) is opened
    assert '<summary>Photo rules</summary>' in page


def picture_of(data_uri):
    data = data_uri.removeprefix("data:image/jpeg;base64,")
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB"))


def lines_in(pixels):
    """Where the pure green and red lines are."""
    red, green, blue = (pixels[..., i].astype(int) for i in range(3))
    return (
        (green > 150) & (red < 90) & (blue < 90),
        (red > 200) & (green < 70) & (blue < 70),
    )


def test_a_measured_card_also_comes_back_straightened(front):
    result = photo_check.check(front, "front")

    pixels = picture_of(result.straightened)
    px = centering.PX_PER_MM
    room = 3 * px  # of paper around the card
    height, width = pixels.shape[:2]
    assert (width, height) == (63 * px + 2 * room, 88 * px + 2 * room)
    green, red = lines_in(pixels)
    # Upright: the card's edge runs straight down, 3 mm in from each side, and
    # the inside of its border as far in as was measured.
    middle = slice(height // 3, 2 * height // 3)
    for mask, left, right in (
        (green, room, width - room),
        (red, room + result.found.left * px, width - room - result.found.right * px),
    ):
        columns = np.flatnonzero(mask[middle].mean(axis=0) > 0.9)
        assert columns.min() == pytest.approx(left, abs=4)
        assert columns.max() == pytest.approx(right, abs=4)


def test_the_widths_sit_around_the_straightened_card(client, item, front):
    response = upload(client, item, "front", front, uuid.uuid4())

    page = " ".join(response.content.decode().split())
    check = CenteringCheck.objects.get()
    assert f'<img src="{response.context["result"].straightened}"' in page
    for name, width in (("top", check.front_top), ("bottom", check.front_bottom)):
        assert f"{name.capitalize()} <strong>{width:.1f}</strong> mm" in page
    for name, width in (("left", check.front_left), ("right", check.front_right)):
        assert f"{name.capitalize()}<br><strong>{width:.1f}</strong> mm" in page


def test_a_refused_photo_comes_back_as_it_was_taken(client, item):
    photo = photograph(draw_full_art(), angle=-7)  # found, but with no border

    response = upload(client, item, "front", photo, uuid.uuid4())

    result = response.context["result"]
    assert result.refusal and not result.straightened
    height, width = picture_of(result.picture).shape[:2]
    assert width == centering.WORK_WIDTH
    page = response.content.decode()
    assert 'class="measured"' not in page and 'class="ruler"' not in page
    assert "Take or choose the front photo</label>" in page  # not "Retake"
    assert "Add both photos to see what the centering allows." in page


def test_one_side_shows_its_rulers_and_asks_for_the_other(client, item, front):
    response = upload(client, item, "front", front, uuid.uuid4())

    page = response.content.decode()
    assert page.count('class="ruler"') == 2
    assert "Add the back photo too, to see what the centering allows." in page
    assert "Centering allows" not in page and 'class="answer"' not in page


def test_both_sides_give_the_result_under_both_photos(client, item, front, back):
    visit = uuid.uuid4()
    upload(client, item, "front", front, visit)

    page = upload(client, item, "back", back, visit).content.decode()

    assert page.count('class="ruler"') == 4
    assert "<h2>Centering allows" in page and "Is grading worth it?" in page


def test_the_label_comes_last(client, item):
    page = client.get(reverse("centering", args=[item.pk])).content.decode()

    places = [page.index(text) for text in ('id="side-back"', 'id="result"', 'name="label"')]
    assert places == sorted(places)


def test_the_photo_button_is_a_label_on_a_focusable_input(client, item):
    page = client.get(reverse("centering", args=[item.pk])).content.decode()

    for side in ("front", "back"):
        # Right after its input, which the stylesheet relies on for the focus
        # ring. The input isn't hidden in a way that would skip it on Tab.
        assert re.search(
            rf'<input type="file" name="photo" id="photo-{side}" class="photo-input"'
            rf'[^>]* required>\s*<label for="photo-{side}" class="take">',
            page,
        )
