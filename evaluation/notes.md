# Centering check: results on real photos

Newest at the bottom. Photos stay out of git, in `centering_debug/originals/`.

## 2026-12-22: first real photos

Four cards, front and back, so eight phone photos on blue paper: Solgaleo
105/128, Scraggy 094/128, Zoroark 096/128 and Victini 013/128, all from the same
set. **All four cards were holo**, so the fronts have foil borders. Nothing here
says how the check does on cards without foil.

These cards were used to develop the check, so they must not be among the 40
evaluation cards.

### First run: 2 of 8 measured

Only the Zoroark and Victini fronts were measured. The other six (all four
backs, Solgaleo's front and Scraggy's front) were refused with "no clear
four-sided shape". Parts of the card's edge were about as bright as the blue
paper, which left gaps in the outline.

The refusals hid a second fault. Given outlines placed by hand, the border step
returned wrong ratios for five of those six, without any warning. It waited for a
fixed colour difference that the backs' borders never reach, and Solgaleo's foil
varies more under glare than its border differs from the frame.

### After fixing the inner edge

The border is now the outermost colour step found at about the same depth along
the whole side. The outline step hasn't changed, so **on its own the check still
measures 2 of 8**. With hand-placed outlines for the other six, 7 of 8 are
measured and one is refused.

| Photo | Outline | L/R before | L/R after | T/B before | T/B after |
|---|---|---|---|---|---|
| 3007 Solgaleo front | hand | 54.4 (wrong) | refused | 69.0 (wrong) | refused |
| 3008 Solgaleo back | hand | 68.1 (wrong) | 52.1 | 52.5 | 52.5 |
| 3009 Scraggy front | hand | 54.9 | 54.8 | 51.6 | 51.6 |
| 3010 Scraggy back | hand | 52.4 (wrong) | 55.7 | 52.7 | 52.7 |
| 3011 Zoroark front | found | 55.9 | 56.0 | 50.2 | 50.2 |
| 3012 Zoroark back | hand | 55.9 (wrong) | 55.6 | 51.5 | 51.3 |
| 3013 Victini front | found | 56.3 | 56.2 | 53.0 | 53.2 |
| 3014 Victini back | hand | 54.8 (wrong) | 58.3 | 54.2 | 54.2 |

"Wrong" was judged by eye from where the lines fell. Zoroark's back gave nearly
the right L/R by luck: both borders came out several millimetres too wide.

Solgaleo is refused because a rainbow of glare runs along its bottom border,
over the small print. The real edge there is only 1.5 times stronger than the
glare; on the other 31 sides it is at least 10 times stronger than anything in
the border.

### Curved edges

The cards' sides look slightly bowed, probably because foil cards curl. Measuring
from the real edge at each point instead of from a straight line changed the 14
ratios by 0.3 points on average and 0.6 at most.

### Limits

- The true ratios are unknown: no card was measured with a ruler or calipers.
- The limits in `cards/centering.py` were chosen while looking at these eight
  photos and synthetic cards, so this is not an independent test.

## 2026-12-22: thinner borders, and white paper

**Range fix.** The border search used to start at 1.5 mm, so anything past about
75/25 was refused, and some synthetic 80/20 cards got a wrong ratio. It now
starts at 0.5 mm. Synthetic fronts and backs at 80/20 and 90/10 are measured
within 1 point. No real card that far off center has been tried. The eight
photos above gave the same results, to within 0.1 point.

**White paper.** Solgaleo (holo) again, front and back, on plain white paper.

| Photo | Outline | L/R | T/B |
|---|---|---|---|
| 3015 Solgaleo front, white | found | refused | refused |
| 3016 Solgaleo back, white | found | 52.2 | 52.2 |
| 3008 Solgaleo back, blue | hand | 52.1 | 52.5 |

- **Outline:** found on both photos, within a pixel or two of the real edges.
  Both had needed a hand-placed outline on blue paper. The outline code is the
  same, so white paper made the difference, but this is only one card.
- **Back:** within 0.3 points of the blue photo, and the wider border is on the
  same side of the card in both. The white photo was taken sideways, with the
  card about half the size, and came out upside down, so left and right (and top
  and bottom) are swapped in its widths.
- **Front:** still can't be measured. The message names only the left border, but
  all four sides fail. The silver border and silver frame are nearly the same
  colour, glare crosses the left and bottom borders, and the photo is darker than
  the one on blue. The right edge is about a third as strong as on blue. The left
  and top edges can be seen by eye, but don't stand out enough from the foil
  for the check to trust them.

## 2026-12-23: the evaluation cards

30 cards, **fronts only**. `cards.csv` labels each with its number in the
original scans (`Desktop/Pokemon`, outside git). None of them is one of the four
cards used to develop the check.

| Numbers | Scan |
|---|---|
| 5, 6 | `pokemon-.jpg` |
| 9 to 11 | `pokemon-0001.jpg` |
| 16 | `pokemon-0002.jpg` |
| 19 to 24 | `pokemon-0006.jpg` |
| 25 to 30 | `pokemon-0007.jpg` |
| 31 to 36 | `pokemon-0008.jpg` |
| 37 to 42 | `pokemon-0010.jpg` |

The other scan pages, and the other cards on these pages, are left out because
they have cut-off borders or backs that can't be matched.

**Why fronts only.** Many backs can't be matched to their card. Of these 30, 14
have a back known only to be one of a group of four or five (21 to 24, 26 to 30
and 31 to 35). The backs of 5, 6, 9, 10 and 11 were never scanned. So nothing
here says how accurate the check is on backs.

**Never use these for an accuracy number:** the images in `Pokemon_photos 2` and
in `Synthetic_card_backs`. They were edited or generated, so they don't show
where a real card's borders are.

## 2026-12-23: measuring the borders by hand

All 30 fronts were measured from the 600 dpi scans with `measure_borders.py`,
which uses nothing from the check. On each side, zoomed in on one line across it,
I clicked the card's edge and then the inner edge of the border. Ten cards came
round again at the end for a second look. The tool showed no widths or ratios,
and no card was skipped. `measurements.csv` has the widths and click positions.

**Card 35** has a black line printed inside its border. I clicked past it, where
the art starts, on all four sides both times, so its borders include the line.

**Card size.** From the edge clicks, the 30 cards average 63.04 by 87.91 mm. A
card is 63 by 88 mm.

**Second looks.** A ratio point is one point of a ratio such as 55/45. Over the
20 ratios (left to right and top to bottom on 10 cards), the second look differs
from the first by 0.5 points on average and 2.7 at most (card 30, top to bottom).
This shows how much the clicks vary, not how close they are to the truth.

**For the accuracy test,** the 10 cards measured twice will use the average of
both looks.

## 2026-12-24: new evaluation cards

23 of the 30 cards were lost. The test is now 29 cards, still fronts only: the
seven left (36 to 42) and 22 new ones (43 to 65, without 51, which is the Zoroark
used to build the check). The new fronts are on `pokemon-0012.jpg`, `0014`,
`0016` and `0018`, six to a page.

**Why the split was redrawn.** The old 15 and 15 was drawn from cards that are
mostly gone. No test photo had been run through the check, so nothing had been
tuned on either half.

**Sleeved cards are counted separately.** 36 to 42 are in sleeves and the others
aren't. The split draws them on their own (3 to build on and 4 held back, against
11 and 11 of the others), and their accuracy is reported apart from the rest.

**Photos.** `photos.csv` names each card's front and back photo, and which way the
top of the card points in each. The photos stay out of git. All of them were
taken in the same light.

**No photo is turned first.** iPhones often save flat shots sideways, so the check
gets each one the way it was saved: 7 fronts and 13 backs lie sideways, and the
front of 42 and the back of 38 are upside down. Afterwards, `sides.py` matches the
check's sides to the card's real ones.

**Mostly one set.** 25 of the 29 cards are from the same set as the four cards
used to build the check, so the result mostly describes that set.

**Measurements.** The rows for the 23 lost cards are now in
`measurements_lost.csv`. `measurements.csv` keeps those of 36 to 42, and the 22
new cards are added to it, five of them measured twice. As before, a card
measured twice is judged against the average of both looks.

## 2026-12-24: measuring the new cards

The 22 new fronts were measured the same way as before, and five of them came
round again (45, 60, 61, 64 and 65).

**Card size.** From the edge clicks, the 29 cards average 63.02 by 87.93 mm.

**Second looks.** Nine cards have been measured twice: four on 2026-12-23 and
five now. Over their 18 ratios, the second look differs from the first by 0.3
points on average and 1.3 at most (card 61, left to right).

## 2026-12-24: choosing borders in pairs

Building cards only. The check used to take the outermost step on each side and
refuse if anything outside it was more than an eighth as strong. The card's own
edge, foil texture and small print broke that rule on most sides. Now it keeps
every step that passes the limit and picks opposite borders together: the pair
that adds up to 4.5 to 7.5 mm and whose weaker step is strongest. The outline
step hasn't changed.

| 14 building fronts | Before | After |
|---|---|---|
| Measured | 0 | 8 |
| Refused, no outline found | 6 | 6 |
| Refused, border not found | 8 | 0 |
| Average error | none | 1.2 points |
| Largest error | none | 2.9 points (card 57, top to bottom) |
| Ratios within 2 points | none | 13 of 16 |

All 8 measured cards are unsleeved. The 3 sleeved ones have no outline yet, so
nothing here says how the check does through a sleeve.

**Left to right leans one way.** On all 8 cards the check gives the left border a
bigger share than the hand measurement does, by 0.7 to 2.6 points. Top to bottom
is mixed: lower on 5 cards, the same on 1 and higher on 2. The cause isn't known
yet.

**When it refuses.** It refuses if a pair with a different ratio is at least 0.6
times as strong, or if one lies outside the chosen pair, however faint. The
second rule came from 180 synthetic foil fronts, some with the picture's edge
only 1 to 2 mm inside the border. Without it, 12 got a wrong ratio, because the
picture's edge is stronger than the border's.

| 180 synthetic foil fronts | Right | Refused | Wrong |
|---|---|---|---|
| Before | 60 | 120 | 0 |
| Pairs, without the second rule | 59 | 109 | 12 |
| Pairs, as it is now | 46 | 134 | 0 |

So on synthetic foil it refuses a little more than before. "Right" there means
both ratios within 2 points.

**Not an independent test.** The rule was designed on these same 8 fronts. The
held-back cards weren't opened.

## 2026-12-24: finding each side of the card on its own

Building cards only. The check used to need one closed outline with exactly four
corners. Now it finds a rough card shape with thin marks cleared, then the
outermost straight line near each side that has an edge along at least half of
the side's middle. The card's corners are where the four lines cross.

| 14 building fronts | Before | After |
|---|---|---|
| Measured | 8 | 10 |
| Refused, no card found | 6 | 3 (all sleeved) |
| Refused, more than one pair of borders fits | 0 | 1 (card 45) |
| Average error | 1.2 points | 1.2 points |
| Largest error | 2.9 points | 3.6 points (card 49, top to bottom) |
| Ratios within 2 points | 13 of 16 | 16 of 20 |

The outline is now found on all 11 unsleeved cards. 47 and 62 are newly measured.
On the 8 cards measured both times, the average error rose slightly, from 1.2 to
1.3 points. A photo takes under half a second on the laptop.

**Sleeves.** Finding sides one at a time makes it possible to take a sleeve's edge
for the card's: a first version did that on the right of card 39 and was about 7
points wrong. So a photo is now refused if, on any side, there is paper just
inside the edge, or a faint straight line outside it. A table's or paper's edge
close beside the card can trigger this too.

| Photos of sleeved cards | Refused | Right | Wrong |
|---|---|---|---|
| The 3 building cards | 3 | 0 | 0 |
| Those 3 turned, shrunk, blurred, or with the light changed (36 in all) | 36 | 0 | 0 |
| Synthetic sleeves with random margins | 398 | 2 | 0 |

"Right" means both ratios within 2 points. The limits were chosen while looking at
these photos, and only for clear sleeves on light paper. Sleeves with a coloured
or printed edge weren't tried.

### Known limits

- **Left to right still leans one way.** On all 10 cards the check gives the left
  border a bigger share than the hand measurement does, by 0.8 to 2.3 points. The
  outline sits on the thin shadow beside the card, not on the card's own edge.
  Moving the line past the shadow was tried: it fixed some cards and made others
  worse, so it's left alone.
- **Very bright photos can be wrong.** Brightening card 52's photo by half, in
  software, put its ratio 8.1 points off, because the outline landed on a shadow
  further from the card. The version before this one was 7.6 off on the same
  picture.
- **A border as bright as the paper hides the card's edge.** The outline step only
  looks at brightness, so a synthetic yellow border on light grey paper was
  refused, though the colours are easy to tell apart.
- **Dark or blurred photos are mostly refused,** as before.

## 2026-12-24: the same brightness for every photo

Building cards only. Before looking for the card, the check now scales each photo
so its paper is at 125 out of 255. It reads the paper from a strip along each edge
of the photo and takes the middle of the four, so a dark table along one side
doesn't count. In the 14 original photos the paper runs from about 105 to 160.

To test it, each of the 14 front photos was made darker and brighter at full size,
in software, and saved again as a JPEG. Errors are in points.

| Brightness | Measured before | Average, largest error | Measured after | Average, largest error |
|---|---|---|---|---|
| 0.3 | 0 | none | 9 | 1.4, 3.6 |
| 0.4 | 0 | none | 10 | 1.3, 3.6 |
| 0.5 | 1 | 2.2, 3.8 | 10 | 1.3, 3.6 |
| 0.6 | 3 | 1.7, 3.7 | 10 | 1.3, 3.7 |
| 0.8 | 8 | 1.2, 3.7 | 10 | 1.2, 3.6 |
| 1 (the original) | 10 | 1.2, 3.6 | 10 | 1.3, 3.7 |
| 1.2 | 8 | 1.1, 2.9 | 10 | 1.2, 3.7 |
| 1.4 | 7 | 1.1, 3.1 | 9 | 1.1, 3.7 |
| 1.5 | 4 | 1.2, 3.3 | 10 | 1.1, 4.1 |
| 1.6 | 4 | 3.5, 8.1 | 10 | 1.1, 3.8 |
| 1.8 | 3 | 3.1, 7.9 | 7 | 1.1, 4.2 |
| 2 | 1 | 2.5, 5.1 | 1 | 0.7, 0.7 |
| 2.5 | 1 | 3.0, 5.2 | 0 | none |

16 of the 20 ratios on the original photos are within 2 points, as before. The 3
sleeved cards were refused at every brightness.

**Too bright.** A photo is refused if more than 3% of it has *any* colour channel
washed out (254 or more). Counting only pure white was too late: card 63 at twice
the brightness was 5 points wrong with 0.03% pure white, but 7.6% by this rule.
The original photos are all at 0.3% or less. 13 of the 14 copies at 2 times are
refused this way, and all 14 at 2.5.

**A second look in colour.** Setting bright paper to 125 also shrinks the
difference in brightness between a yellow border and white paper, which hid the
card's edge on synthetic cards. If no card is found from brightness, the check now
tries once more with the colours. That fixes the yellow border noted as a limit
above. Using the colours every time was less reliable, because they also pick up
the paper's grain.

**A bug fixed.** The border step could accept a line nearer the edge than the 0.5
mm it starts from. On one synthetic card that made the ratio 50 points wrong.

**Other checks.** The 36 turned, shrunk, blurred or relit photos of sleeved cards
are still all refused. Of 400 synthetic sleeves, 388 are refused and 12 measured,
at most 3.5 points off.

### Known limits

- The copies were made in software. A phone in dim or strong light also changes
  noise, contrast and colour, which this doesn't test.
- Raising the contrast of card 52's photo, not just its brightness, still puts it
  7.7 points off.
- A plain silver border on white paper, with no shadow beside it, is refused.
- The paper level, the 3% and the second look were chosen on these same photos.

## 2026-12-24: measuring the backs

The backs of the 22 unsleeved cards were measured by hand from the scans, the same
way as the fronts, and saved to `measurements_back.csv`. Five came round again
(45, 60, 61, 64 and 65).

**46 and 47 were mixed up.** On `pokemon-0013.jpg` these two backs traded places:
the back in spot 46 (bottom left) belongs to card 47, and the back in spot 47
(bottom middle) belongs to card 46. This was checked against the real cards. The
two labels are now swapped in `measurements_back.csv` and `card_boxes_back.csv`.
Only the labels changed, not the clicks or widths. The scan itself is as it was.

**Card size.** From the edge clicks, the 22 backs average 62.92 by 87.84 mm.

**Border totals.** Left and right add up to 6.29 mm on average (6.15 to 6.47), and
top and bottom to 6.99 mm (6.82 to 7.15).

**Second looks.** Over the 10 ratios measured twice, the second look differs from
the first by 0.3 points on average and 0.6 at most (card 64, left to right).

## 2026-12-24: shadows, hidden borders and the backs

Building cards only, plus synthetic cards. No held-back photo was opened. This is
the first run on the backs. Three changes:

- **A shadow isn't a sleeve.** 52, 64 and 65 were refused because their shadow ends
  in a straight line on the left. A line outside the card is now accepted if the
  paper gets 7 to 16% darker there once, in red, green and blue alike, and stays
  within 4% up to the card. On those three it gets about 12% darker and varies by
  3.4% at most. The sleeve lines looked at, on 39 and 42, vary by at least 5.2%.
  Lines on two opposite sides are never accepted, because light comes from one
  direction.
- **A border hidden by glare.** English backs are all the same, so if one border is
  missing the check looks for a weaker step where the opposite one says it should
  be: 6.3 mm in all for left and right, 7.0 for top and bottom, give or take 0.4.
  Only for backs, so the upload page now tells the check which side it has.
- **The thin shadow beside the card.** If the paper right next to a side is at least
  7% darker than the paper 3 to 6 mm out, the side moves in to the first darkest
  point. This is what made the left border too wide.

| Unsleeved building cards | Fronts before | Fronts after | Backs before | Backs after |
|---|---|---|---|---|
| Measured | 10 of 11 | 10 of 11 | 6 of 11 | 11 of 11 |
| Average error | 1.3 points | 1.0 points | 1.2 points | 0.8 points |
| Largest error | 3.7 points | 3.8 points | 3.3 points | 2.0 points |
| Ratios within 2 points | 16 of 20 | 18 of 20 | 9 of 12 | 22 of 22 |

45's front is still refused, because more than one pair of borders fits. Both front
ratios over 2 points are 49's: 2.2 left to right and 3.8 top to bottom.

**Darker and brighter copies,** made as before. Each cell is how many of the 11
unsleeved cards were measured, then the average and largest error in points.

| Brightness | Fronts before | Fronts after | Backs before | Backs after |
|---|---|---|---|---|
| 0.3 | 9: 1.3, 3.7 | 9: 1.1, 3.8 | 5: 1.4, 3.5 | 10: 0.8, 1.8 |
| 0.4 | 10: 1.3, 3.8 | 10: 1.1, 3.8 | 6: 1.2, 3.6 | 11: 0.8, 1.9 |
| 0.5 | 10: 1.2, 3.8 | 10: 1.1, 3.8 | 6: 1.2, 3.4 | 11: 0.8, 1.9 |
| 0.6 | 10: 1.3, 3.7 | 10: 1.1, 3.7 | 6: 1.2, 3.5 | 11: 0.7, 1.9 |
| 0.8 | 10: 1.3, 3.7 | 10: 1.0, 3.7 | 6: 1.2, 3.5 | 11: 0.8, 1.8 |
| 1 (the original) | 10: 1.3, 3.7 | 10: 1.0, 3.8 | 6: 1.2, 3.3 | 11: 0.8, 2.0 |
| 1.2 | 10: 1.2, 3.9 | 10: 0.9, 3.9 | 6: 1.2, 3.4 | 11: 0.8, 1.9 |
| 1.4 | 9: 1.1, 3.7 | 9: 1.0, 3.7 | 6: 1.2, 3.5 | 11: 0.8, 1.9 |
| 1.5 | 10: 1.1, 3.9 | 10: 1.1, 3.9 | 6: 1.2, 3.5 | 11: 0.7, 1.8 |
| 1.6 | 10: 1.2, 3.8 | 10: 1.2, 3.8 | 6: 1.2, 3.5 | 11: 0.7, 1.9 |
| 1.8 | 7: 1.0, 4.2 | 7: 0.9, 2.9 | 0 | 0 |
| 2 | 1: 0.6, 0.7 | 1: 1.6, 2.2 | 0 | 0 |
| 2.5 | 0 | 0 | 0 | 0 |

At 1.8 and up every back is refused as too bright.

**Sleeves.** 39, 41 and 42 are refused at every brightness, front and back. So are
all 144 copies of them turned, shrunk, blurred, mirrored or with the light or
contrast changed (24 for each side of each card, the original included). Of 300
synthetic sleeves, some with darker paper inside, 4 are measured, at most 2.5
points off. It was 4 before too.

**The unsleeved cards changed the same ways.** Of 264 copies of the backs, 242 are
measured instead of 139, and no ratio is over 3 points off (2.9 at most). Of 264
copies of the fronts, 221 are measured instead of 220, and 33 of 420 ratios are over
3 points off instead of 34 of 422.

### Known limits

- **Blur and contrast still move the fronts.** 52's front is 8.3 points off with 40%
  more contrast and 5.8 off when shrunk to 60%.
- **Backs now lean slightly the other way:** the left border's share is 1.1 points
  too small on average. Stopping a pixel short of the darkest point would halve
  that, but nothing about the photos says why it should, so it's left alone.
- **English backs only.** A Japanese back may have other totals. It could then be
  refused, or a weak line in the wrong place could be used.
- The border totals were checked against the hand measurements of all 22 backs, held
  back ones included. The 11 building backs alone give the same 6.3 and 7.0.
- The limits were chosen on these same photos, so this isn't an independent test.

## 2026-12-24: naming cards from their front photos

The first run of `evaluate_identification`, on the 14 building fronts, once with
each model at low effort. Nothing was tuned before or after. No held-back photo
was opened.

| | claude-haiku-5-5 | claude-sonnet-5-6 |
|---|---|---|
| Best match right | 14 of 14 | 14 of 14 |
| Right card anywhere in the list | 14 of 14 | 14 of 14 |
| Average time | 1.6 s | 1.7 s |
| Average cost | $0.00062 | $0.01213 |
| Stamp read right, on the 12 stamped cards | 8 | 12 |

**What Haiku misread.** Checked against the photos, where every stamped card
carries the "30" Pikachu and "30C EN" in the corner.

| Card | Misread |
|---|---|
| 41 Chandelure | set code empty, though it prints 30C |
| 49 Yveltal | stamp "25th", and set code "30CEN" with the language letters |
| 52 Cosmog | no stamp |
| 56 Cherubi | stamp "25th" |
| 57 Lunala | stamp "25th" |

Sonnet misread none of these fields. The names, numbers and set sizes of both
models led to the right card every time.

**Why the wrong stamps didn't matter here.** None of the 14 is a reprint. A "25th"
on a 30th card looks the name up in `cel25cc`, finds nothing, and changes
nothing. A reprint with a missed or wrong stamp would come back as the original,
or as the other anniversary's reprint.

**Limits.** 14 cards, 12 of them from one set, all in English, and one run each.
No reprint, so that rule has only been tried on made-up readings.

## 2026-12-25: naming again, after changing the field descriptions

The descriptions of the number and set code now explain promos that print
"SVP EN 045". `claude-sonnet-5-6` became the default, and the 14 building fronts
were run once more with it. No held-back photo was opened.

The best match was right on 14 of 14, the same as before. No name, number, set
size, set code or stamp was read differently. It took 1.6 seconds and $0.0123 a
card, $0.17 in all.

None of the 14 is a promo or a reprint, so neither the new wording nor the new
reprint rules have been tried on a real card.

## 2026-12-25: rules of the final test, written before it's run

**What's tested.** The 15 held back cards: 11 unsleeved and 4 in sleeves. They're
tested with both sets of photos:

| Set | Photos of the held back cards |
|---|---|
| First | 15 fronts, and the backs of the 11 unsleeved cards |
| Night, with a lamp | Fronts and backs of the 11 unsleeved cards |

**How.** One command, `python manage.py evaluation_report --held-back`, with the
code as committed before the run. Centering goes through the upload page's code,
naming uses `claude-sonnet-5-6`, and the grade limits are the app's own. The hand
measurements are the ones already saved.

**Before the run.** The 44 night photos go in `Desktop/Pokemon/Photos at night`,
in card number order, front then back. Every card must look upright in Finder, and
a photo that doesn't is turned there. This is checked by eye: no held back photo
goes through any code before the run.

**It runs once.** The command saves its report to `report_held_back.txt`, and
running it again only prints that file. If Claude or TCGdex can't be reached, or
Claude turns the request away (a bad key, no permission, a missing model or the
spending limit), it stops before saving or showing anything, and is started again.
Everything else counts as it comes out, including refused photos and wrong names.

**Nothing is changed afterwards to improve the numbers.** Not the check, the
naming, the grade limits, the measurements, the photos, the split or the way
anything is counted. If the check is improved later, these cards are no longer
unseen, and any later number on them says so.

**Whatever comes out gets published,** with the report and the result tables
committed as they are.

**How things are counted.**

- **Error:** how far a ratio is from the hand-measured one, in points. A measured
  photo gives two: left to right and top to bottom. A refused photo gives none and
  is counted as refused.
- **Within 2 points:** the share of ratios with an error of 2.0 or less.
- **Error range:** the size that covers 90 percent of the errors, for unsleeved
  fronts and backs separately, both sets together. The app will use this to say
  when a card is too close to call.
- **Grade agreement:** for each card with both sides measured, whether the highest
  grade the app allows from its own widths is the one it allows from the hand
  measurements, at PSA, Beckett and TAG.
- **Naming:** whether the best match is the card's `tcgdex_id`.
- **Sleeved cards** are reported separately.

**What it can't show.** The two sets are the same cards, so twice the photos isn't
twice the cards. With 11 unsleeved cards, the error range is a rough figure.

## 2026-12-25: the report on the building cards

The first run of `evaluation_report`, with the first set of photos and the naming
results saved above. Nothing about the check or the naming changed. No held back
photo was opened.

| Unsleeved | Fronts | Backs |
|---|---|---|
| Measured | 10 of 11 | 11 of 11 |
| Average, largest error | 1.0, 3.8 points | 0.8, 2.0 points |
| Ratios within 2 points | 18 of 20 | 22 of 22 |
| Error range | 1.8 points | 1.8 points |

**Grades.** 10 cards had both sides measured. At each of PSA, Beckett and TAG, the
app's highest grade was the hand measurements' on 8 of them. The two it got wrong
are 56, a grade too high, and 65, a grade too low.

All 3 sleeved fronts were refused. The best match was right on 11 of 11
unsleeved and 3 of 3 sleeved cards.
