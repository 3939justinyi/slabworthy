"""Measure card borders by hand. The clicks are the accuracy test's answer key.

    python evaluation/measure_borders.py            # fronts
    python evaluation/measure_borders.py --backs

It zooms in on the middle of each side of each card in cards.csv still to be
measured and draws a line across it: click the card's edge, then the inner edge
of the border. Widths and click positions go to measurements.csv after every
card, or to measurements_back.csv for backs. It shows no widths or ratios, and
uses nothing from cards/centering.py.
"""

import argparse
import csv
import sys
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path

from measurements import BACK_PAGES, PAGES, Session, page_name
from PIL import Image, ImageDraw, ImageTk

HERE = Path(__file__).resolve().parent
RULES = (
    "The scanner left a dark shadow just outside each top edge. Click where the "
    "card starts, not on the shadow.",
    "If a card is in a sleeve, click the card's edge and not the sleeve's.",
    "If a line is printed inside the border, like on card 35, click past it, "
    "where the art starts.",
)
BACK_RULES = (
    "The inner edge of a back is where the solid dark blue stops.",
    RULES[0],  # the shadow above the top edge is on the backs' scans too
)
ZOOM = 4  # screen points for each scan pixel
VIEW = 760  # points across the zoomed view: 190 scan pixels, or 8 mm
INSET = 47  # the view is centred this far inside the edge: 2 mm
# Sides where art covers the inner edge at the middle. The line starts this many
# scan pixels along instead: down for left and right, rightwards for top.
CLEAR_SPOTS = {
    ("36", "right"): -90,
    ("37", "right"): -110,
    ("39", "right"): -30,
    ("40", "right"): -80,
    ("41", "right"): -65,
}
STEP, BIG_STEP = 24, 118  # arrow keys move 1 mm, or 5 mm with Shift
PANEL = 320
OFF_PAGE = (90, 150, 200)  # plain blue, so it can't be taken for a shadow
ARROWS = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}


def view_of(page, origin):
    """The square of the page that the zoomed view shows, from its top left."""
    span = VIEW // ZOOM
    view = Image.new("RGB", (span, span), OFF_PAGE)
    view.paste(page, (-origin[0], -origin[1]))
    return view


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as file:
        return {row["label"]: row for row in csv.DictReader(file)}


@dataclass(frozen=True)
class Side:
    """What differs between measuring fronts and backs."""

    name: str
    pages: dict  # the first card number on each page of scans
    boxes: str  # the file saying roughly where each card is on its page
    out: str  # the file the measurements go to
    rules: tuple


FRONTS = Side("Card", PAGES, "card_boxes.csv", "measurements.csv", RULES)
BACKS = Side(
    "Back", BACK_PAGES, "card_boxes_back.csv", "measurements_back.csv", BACK_RULES
)


class App:
    def __init__(self, root, scans, out, card_side=FRONTS):
        self.root = root
        self.scans = scans
        self.card_side = card_side
        cards = read_csv(HERE / "cards.csv")
        self.names = {label: row["note"].split(";")[0] for label, row in cards.items()}
        # Roughly where each card is on its page. Only used to aim the zoom.
        self.boxes = {
            label: [int(row[k]) for k in ("left", "top", "right", "bottom")]
            for label, row in read_csv(HERE / card_side.boxes).items()
        }
        self.session = Session(list(cards), out)
        self.pages = {}
        self.shown = None  # the (card, side) on screen
        self.pan = [0, 0]
        self.origin = (0, 0)  # scan pixel at the view's top left corner
        self.ready_at = 0
        self.message = ""
        self._build()
        self._render()

    def _build(self):
        self.root.title("Measure borders")
        self.root.configure(bg="white")
        self.root.resizable(False, False)
        self.canvas = tk.Canvas(
            self.root,
            width=VIEW,
            height=VIEW,
            highlightthickness=0,
            bg="gray70",
            cursor="crosshair",
        )
        self.canvas.grid(row=0, column=0)
        self.canvas.bind("<Button-1>", self._click)
        panel = tk.Frame(self.root, bg="white", padx=14, pady=10)
        panel.grid(row=0, column=1, sticky="n")

        def label(size=13, weight="normal", colour="black"):
            widget = tk.Label(
                panel,
                font=("Helvetica", size, weight),
                fg=colour,  # set both, or dark mode can print white on white
                bg="white",
                wraplength=PANEL,
                justify="left",
                anchor="w",
            )
            widget.pack(fill="x", pady=2)
            return widget

        self.title = label(18, "bold")
        self.name = label()
        self.overview = tk.Label(panel, bg="white")
        self.overview.pack(pady=4)
        self.side = label(22, "bold")
        self.step = label(14)
        self.warning = label(13, "bold", "#b00020")
        for rule in self.card_side.rules:
            label(13).configure(text="• " + rule)
        label(11, colour="gray30").configure(
            text="Arrows slide along the side or nudge the view (Shift for bigger "
            "steps). U or ⌘Z undoes. S skips the card."
        )
        buttons = tk.Frame(panel, bg="white")
        buttons.pack(fill="x", pady=4)
        tk.Button(buttons, text="Undo", command=self.undo).pack(side="left")
        tk.Button(buttons, text="Skip card", command=self.skip).pack(side="left")
        self.retry = tk.Button(
            panel, text="Measure skipped cards", command=self.retry_skipped
        )

        for key in ("<Key-u>", "<Key-U>", "<Command-z>", "<BackSpace>"):
            self.root.bind(key, lambda event: self.undo())
        for key in ("<Key-s>", "<Key-S>"):
            self.root.bind(key, lambda event: self.skip())
        for name, (dx, dy) in ARROWS.items():
            self.root.bind(f"<{name}>", lambda e, x=dx, y=dy: self.move(x, y, STEP))
            self.root.bind(
                f"<Shift-{name}>", lambda e, x=dx, y=dy: self.move(x, y, BIG_STEP)
            )

    # What the user does

    def _click(self, event):
        # A double click must not land its second half on the next side.
        if self.session.task is None or time.monotonic() < self.ready_at:
            return
        across = 0 if self.session.side in ("left", "right") else 1
        position = self.origin[across] + (event.x, event.y)[across] / ZOOM
        line = self.origin[1 - across] + VIEW // ZOOM // 2
        if self.session.click(position, line):
            self.message = ""
        else:
            self.message = (
                "The second click has to be further into the card than the first. "
                "Click again, or undo to redo the edge."
            )
        self._render()

    def undo(self):
        self.session.undo()
        self.message = ""
        self._render()

    def skip(self):
        if self.session.task is not None:
            self.session.skip()
            self.message = ""
            self._render()

    def retry_skipped(self):
        self.session.retry_skipped()
        self._render()

    def move(self, dx, dy, step):
        if self.session.task is None:
            return
        upright = self.session.side in ("left", "right")
        if (dy if upright else dx) and self.session.edge is not None:
            self.session.forget_edge()
            self.message = "You slid along the side, so click the edge again."
        self.pan[0] += dx * step
        self.pan[1] += dy * step
        self._render()

    # What's on screen

    def _page(self, number):
        name = page_name(number, self.card_side.pages)
        if name not in self.pages:
            with Image.open(self.scans / name) as image:
                if round(image.info.get("dpi", (0, 0))[0]) != 600:
                    sys.exit(f"{name} isn't a 600 dpi scan.")
                self.pages = {name: image.convert("RGB")}  # one page at a time
        return self.pages[name]

    def _view_centre(self, label, side):
        left, top, right, bottom = self.boxes[label]
        slide = CLEAR_SPOTS.get((label, side), 0)
        middle_x, middle_y = (left + right) // 2, (top + bottom) // 2
        if side in ("left", "right"):
            middle_y += slide
        else:
            middle_x += slide
        return {
            "left": (left + INSET, middle_y),
            "right": (right - INSET, middle_y),
            "top": (middle_x, top + INSET),
            "bottom": (middle_x, bottom - INSET),
        }[side]

    def _render(self):
        self.canvas.delete("all")
        if self.session.task is None:
            self._render_finished()
            return
        self.retry.pack_forget()
        label, this_round = self.session.task
        side = self.session.side
        upright = side in ("left", "right")
        centre = self._view_centre(label, side)
        if self.shown != (self.session.task, side):
            self.shown = (self.session.task, side)
            self.pan = [0, 0]
            if self.session.line is not None:  # undo brought back an edge click
                along = 1 if upright else 0
                self.pan[along] = self.session.line - centre[along]
            self.ready_at = time.monotonic() + 0.4

        span = VIEW // ZOOM
        self.origin = tuple(c + p - span // 2 for c, p in zip(centre, self.pan))
        crop = view_of(self._page(int(label)), self.origin)
        self.photo = ImageTk.PhotoImage(
            crop.resize((VIEW, VIEW), Image.Resampling.NEAREST)
        )
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")

        middle = VIEW // 2
        line = (0, middle, VIEW, middle) if upright else (middle, 0, middle, VIEW)
        self.canvas.create_line(*line, fill="magenta", width=1)
        if self.session.edge is not None:
            at = (self.session.edge - self.origin[0 if upright else 1]) * ZOOM
            tick = (at, middle - 25, at, middle + 25)
            if not upright:
                tick = (middle - 25, at, middle + 25, at)
            self.canvas.create_line(*tick, fill="magenta", width=1)

        number, total = self.session.progress()
        again = "Second look · " if this_round == 2 else ""
        self.title.configure(
            text=f"{again}{self.card_side.name} {label} · {number} of {total}"
        )
        self.name.configure(text=self.names[label])
        self.side.configure(text=f"{side.upper()} side")
        self.step.configure(
            text="1. Click where the line meets the card's edge."
            if self.session.edge is None
            else "2. Now click where it meets the inner edge of the border."
        )
        self.warning.configure(text=self.message)
        self._render_overview(label, upright)

    def _render_overview(self, label, upright):
        """The whole card, with the zoomed part of the line marked on it."""
        left, top, right, bottom = self.boxes[label]
        margin = 60
        card = self._page(int(label)).crop(
            (left - margin, top - margin, right + margin, bottom + margin)
        )
        x, y = (self.origin[0] - left + margin, self.origin[1] - top + margin)
        span = VIEW // ZOOM
        line = (x, y + span // 2, x + span, y + span // 2)
        if not upright:
            line = (x + span // 2, y, x + span // 2, y + span)
        ImageDraw.Draw(card).line(line, fill=(255, 0, 255), width=24)
        card.thumbnail((180, 250))
        self.overview_photo = ImageTk.PhotoImage(card)
        self.overview.configure(image=self.overview_photo)

    def _render_finished(self):
        skipped = self.session.skipped
        text = f"All done.\nSaved to {self.session.path.name}."
        if skipped:
            text += f"\nSkipped: {', '.join(skipped)}."
            self.retry.pack()
        else:
            self.retry.pack_forget()
        self.canvas.create_text(
            VIEW // 2, VIEW // 2, text=text, font=("Helvetica", 22), justify="center"
        )
        self.title.configure(text="Finished")
        for widget in (self.name, self.side, self.step, self.warning):
            widget.configure(text="")
        self.overview.configure(image="")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backs", action="store_true", help="measure the backs")
    parser.add_argument("--scans", type=Path, default=Path.home() / "Desktop/Pokemon")
    parser.add_argument("--out", type=Path, help="where the measurements go")
    args = parser.parse_args(argv)
    args.card_side = BACKS if args.backs else FRONTS
    args.out = args.out or HERE / args.card_side.out
    if args.backs and args.out.resolve() == HERE / FRONTS.out:
        parser.error(f"{FRONTS.out} holds the fronts. Save the backs elsewhere.")
    return args


def main():
    args = parse_args()
    pages = args.card_side.pages.values()
    missing = [n for n in pages if not (args.scans / n).is_file()]
    if missing:
        sys.exit(f"Can't find {', '.join(missing)} in {args.scans}.")
    root = tk.Tk()
    App(root, args.scans, args.out, args.card_side)
    root.lift()
    root.focus_force()
    root.mainloop()


if __name__ == "__main__":
    main()
