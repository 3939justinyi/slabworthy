"""The hand-measuring tool: what it records and the order it asks for cards."""

import ast
import csv

import pytest
from django.conf import settings

from evaluation.measurements import (
    BACK_PAGES,
    EARLIER,
    FIELDS,
    MM_PER_PX,
    SIDES,
    Session,
    border_mm,
    page_name,
)

EVALUATION = settings.BASE_DIR / "evaluation"
LABELS = [row["label"] for row in csv.DictReader(
    open(EVALUATION / "cards.csv", encoding="utf-8"))]
NEW = [label for label in LABELS if label not in EARLIER]
# Edge and inner edge for left, right, top, bottom: 60, 80, 70 and 90 pixels.
CLICKS = (100, 160, 1600, 1520, 200, 270, 2300, 2210)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "measurements.csv"


# Where the line sat along each side.
LINES = (1100, 1110, 800, 810)


def measure(session, clicks=CLICKS):
    for number, position in enumerate(clicks):
        assert session.click(position, LINES[number // 2])


def saved(path):
    with open(path, newline="") as file:
        return list(csv.DictReader(file))


def test_cards_are_asked_for_in_number_order_on_the_right_pages(path):
    assert Session(LABELS, path).task == ("43", 1)
    pages = {36: "0008", 37: "0010", 42: "0010", 43: "0012", 48: "0012",
             49: "0014", 55: "0016", 61: "0018", 65: "0018"}
    for number, page in pages.items():
        assert page_name(number) == f"pokemon-{page}.jpg"


@pytest.mark.parametrize(
    "side, edge, inner",
    [("left", 100, 160), ("right", 160, 100), ("top", 100, 160), ("bottom", 160, 100)],
)
def test_the_inner_edge_is_inward_from_the_edge(side, edge, inner):
    assert border_mm(side, edge, inner) == pytest.approx(60 * MM_PER_PX)
    assert border_mm(side, inner, edge) is None  # clicked the wrong way round
    assert border_mm(side, edge, edge) is None  # double click


def test_eight_clicks_save_one_card_in_millimetres(path):
    session = Session(LABELS, path)
    measure(session, CLICKS[:-1])
    assert not path.exists()

    assert session.click(CLICKS[-1], LINES[-1])

    [row] = saved(path)
    assert list(row) == FIELDS  # no ratios
    assert (row["label"], row["round"]) == ("43", "1")
    widths = [float(row[f"{side}_mm"]) for side in SIDES]
    assert widths == pytest.approx([2.540, 3.387, 2.963, 3.810], abs=0.001)
    assert session.task == ("44", 1)


def test_each_width_is_saved_with_the_clicks_it_came_from(path):
    measure(Session(LABELS, path))

    [row] = saved(path)
    assert list(row)[2:6] == ["left_mm", "left_edge_px", "left_inner_px", "left_line_px"]
    for number, side in enumerate(SIDES):
        edge, inner = CLICKS[2 * number : 2 * number + 2]
        assert float(row[f"{side}_edge_px"]) == edge
        assert float(row[f"{side}_inner_px"]) == inner
        assert int(row[f"{side}_line_px"]) == LINES[number]


def test_quarter_pixel_clicks_survive_a_restart_unchanged(path):
    clicks = [position + 0.25 for position in CLICKS]
    measure(Session(LABELS, path), clicks)
    before = path.read_text()

    session = Session(LABELS, path)
    session.skip()  # rewrites the file from what was read back

    assert path.read_text().startswith(before)


def test_a_click_outside_the_edge_is_not_taken(path):
    session = Session(LABELS, path)
    session.click(100, 1100)

    assert not session.click(40, 1100)
    assert (session.edge, session.line) == (100, 1100)


def test_sliding_along_the_side_drops_the_edge_click(path):
    session = Session(LABELS, path)
    measure(session, CLICKS[:3])

    session.forget_edge()
    session.forget_edge()  # a finished side is left alone

    assert [position for position, line in session.clicks] == list(CLICKS[:2])


def test_undo_takes_back_one_click_even_after_the_card_is_saved(path):
    session = Session(LABELS, path)
    measure(session)

    session.undo()

    assert session.task == ("43", 1)
    assert [position for position, line in session.clicks] == list(CLICKS[:-1])
    assert (session.edge, session.line) == (CLICKS[-2], LINES[-1])
    assert saved(path) == []


def test_stopping_and_coming_back_carries_on_from_the_next_card(path):
    measure(Session(LABELS, path))

    session = Session(LABELS, path)
    assert session.task == ("44", 1)

    # The saved clicks mean undo still takes back just one.
    session.undo()
    assert session.task == ("43", 1)
    assert len(session.clicks) == 7
    assert (session.edge, session.line) == (CLICKS[-2], LINES[-1])
    assert saved(path) == []


def test_skipped_cards_are_recorded_and_can_be_done_later(path):
    session = Session(LABELS, path)
    session.skip()

    assert saved(path)[0]["left_mm"] == ""
    assert Session(LABELS, path).task == ("44", 1)
    assert session.skipped == ["43"]

    session.retry_skipped()
    assert session.task == ("43", 1)
    assert saved(path) == []


def test_five_new_cards_come_round_again_at_the_end(path):
    session = Session(LABELS, path)
    session.skip()
    for _ in NEW[1:]:
        measure(session)

    repeats = session.repeat_labels()
    assert len(set(repeats)) == 5
    assert set(repeats) <= set(NEW[1:])  # not the skipped one or an earlier one
    assert repeats != sorted(repeats, key=int)  # shuffled
    assert session.task == (repeats[0], 2)
    assert session.progress() == (1, 5)
    assert Session(LABELS, path).repeat_labels() == repeats

    for _ in repeats:
        measure(session)

    assert session.task is None
    rows = saved(path)
    assert [row["label"] for row in rows if row["round"] == "2"] == repeats
    assert len(rows) == 27


def test_earlier_measurements_are_neither_asked_for_nor_touched(path):
    lines = (EVALUATION / "measurements.csv").read_text().splitlines(keepends=True)
    earlier = "".join(
        line for line in lines if line.split(",")[0] in ("label", *EARLIER)
    )
    path.write_text(earlier)

    session = Session(LABELS, path)
    assert session.task == ("43", 1)
    assert session.progress() == (1, 22)
    session.undo()  # there's nothing of this sitting's to take back
    assert path.read_text() == earlier

    measure(session)
    assert path.read_text().startswith(earlier)
    for _ in range(20):
        session.undo()
    assert path.read_text() == earlier


def test_lost_cards_keep_their_measurements_in_their_own_file():
    current = saved(EVALUATION / "measurements.csv")
    lost = saved(EVALUATION / "measurements_lost.csv")

    assert {row["label"] for row in current} <= set(LABELS)
    assert len({row["label"] for row in lost}) == 23
    assert not {row["label"] for row in lost} & set(LABELS)


def test_every_card_has_a_position_on_its_page():
    with open(EVALUATION / "card_boxes.csv", newline="") as file:
        boxes = {row["label"]: row for row in csv.DictReader(file)}

    assert list(boxes) == LABELS
    for box in boxes.values():
        left, top, right, bottom = (
            int(box[k]) for k in ("left", "top", "right", "bottom")
        )
        # A card is 63 by 88 mm, about 1490 by 2080 pixels at 600 dpi.
        assert 1420 < right - left < 1620
        assert 2000 < bottom - top < 2200


def test_backs_are_on_their_own_pages():
    pages = {43: "0013", 48: "0013", 49: "0015", 55: "0017", 61: "0019", 65: "0019"}
    for number, page in pages.items():
        assert page_name(number, BACK_PAGES) == f"pokemon-{page}.jpg"


def test_every_unsleeved_back_has_a_position_on_its_page():
    with open(EVALUATION / "card_boxes_back.csv", newline="") as file:
        boxes = {row["label"]: row for row in csv.DictReader(file)}

    assert list(boxes) == NEW  # not the sleeved cards, 36 to 42
    for box in boxes.values():
        left, top, right, bottom = (
            int(box[k]) for k in ("left", "top", "right", "bottom")
        )
        assert 1420 < right - left < 1620
        assert 2000 < bottom - top < 2200


@pytest.mark.parametrize("name", ["measurements.py", "measure_borders.py"])
def test_the_tool_shares_nothing_with_the_check_it_judges(name):
    tree = ast.parse((EVALUATION / name).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.update(f"{node.module}.{alias.name}" for alias in node.names)

    assert not any(part.startswith(("cards", "cv2", "numpy")) for part in imported)
