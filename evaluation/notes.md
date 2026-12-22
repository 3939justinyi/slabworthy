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
