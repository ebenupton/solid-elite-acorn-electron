# Back-porting the BBC Master port's latest speed-ups: the log

The BBC Master port's branch `cpc-backport` (its `docs/BACKPORT_LOG.md` and `docs/speedups.md`, 552ed1c) took about
55 ideas from the CPC port's speed campaign into the Master's source, one per commit, with measured cycles; it went
from 120,599 to 110,240 cycles per flight iteration. This branch (`cpc-backport`, from fb5dc2e) brings the ones that
apply into the Electron port, by hand, in this port's NMOS 6502 and in its source's style, using the Master's plan ids.

This port is not the Master's source: it is the Model B port (disc Elite, two programs, multiplies by quarter squares,
no log tables) reworked for the Electron (main RAM at 1 MHz, the renderer's own layout: [memory-map.md](memory-map.md),
[renderer.md](renderer.md)). So several of the Master's changes have no counterpart here, some are already present in
another form, and the rest were rewritten for this code; the byte budget is this port's (main RAM and bank 4 are full),
so room was ground out of other code first where a change needed it.

**Result:** `make verify` passes on the tip (VERIFY PASS), the game state identical at all 10,000
iterations and every regression passing, at **215,943.3 cycles per flight iteration against 219,541.1 at fb5dc2e:
3,597.8 saved (1.6%)**, 9.26 flight iterations per emulated second against 9.11 (the original 11.47). The
predecessor's 16 commits (to 0a82cbc, 216,931.2) passed the full gate first, then this series' six.

## How a change was measured and checked

Each figure is the gate's comparison (`6-harness/bcompare.mjs --iters 10000 --loose --deadregs --needsites '^MV40'`,
the gate's step 2) on the commit, built on its own: the cycles per flight iteration of the gate's run after the
commit, exact (the emulation is deterministic, and both builds fly the same iterations as the game state is
identical). A figure differs from the commit before it by the change and by the page crossings and main-RAM fetches
that move with the code, and by the frame's wait for the vertical sync, which a small shift in timing can lengthen
or shorten: G2's last fix changed two bytes' initial values, no code's size and nothing that runs but at most a
patch at each launch, and moved the figure by 40.6. So a delta of a few tens of cycles is noise. Bytes are the free space the build reports (`3-assembled-output/memory-map.md`,
`flow-flight.txt`), by region: + spent, - freed.

Beyond the gate (`make verify` on the tip: the comparison, the regressions with key presses, the views and screens,
the sun's parking, the plain-disc build):

- **Maths, on py65** (scratch tests against the code they replace): G3's `lv_mul` against the shift-and-add loop for
  every `a` and 212 values of `v` each, 54,272 cases (exact; 420 to 225 cycles a call); G2's patched MADs against
  `MAD` for every alpha (and the patch's transitions between them), 204,800 cases of A, `(S R)` and the registers,
  comparing A, X, Y, N, Z, C, P, Q, R, S, T and T1 (exact; 152 to 104 cycles a call with its `JSR`).
  `test_routines.py` checks `MVS4` (G2) and `SPS2` (G6) against the original's. It caught a bug in G2's first
  form, which the gate's run could not show: `mv4la` and `mv4lb` started at `&FF` ("nothing patched yet") with the
  bytes assembled for Q = 0, so a first call with ALPHA = `&FF` (which the game never has: its roll and pitch are
  at most 31 in magnitude, but the check draws them from the whole byte) ran the stale bytes. They now start at 0,
  the value the assembled bytes are for.
- **F3** (the zero page `F_FRAME` keeps): a build that wrote `&A5 EOR MCNT` to all of `&06-&27` at the frame's end
  instead of restoring them flew the gate's 10,000 iterations with the game state identical at every one but for `INF`
  (`&20-&21`), which the comparison records: so `INF` alone is kept. `make fpoison=on` builds the kept form with the
  other 32 bytes poisoned at each frame's end (`f_poison`, `gfx-frame_cold.asm`), to repeat the test.
- **The screen.** The gate does not compare an Electron build's screen with the original's (another format). Two of
  this port's builds can be compared, though: `bcompare.mjs --screen` now hashes both screen buffers (`&3000-&7FFF`,
  the space view and the dashboard) at every `MLOOP` when the reference and the candidate are both Electron builds.
  Over the gate's 10,000 iterations, fb5dc2e against 0a82cbc (the predecessor's 16 commits: G1's dashboard, C2,
  F5, S6 among them) and 0a82cbc against the tip (F3, G3's lighting, G2): game state and both screens identical at
  every iteration. So every change here draws exactly what fb5dc2e drew.

## Commits

| Change | Cycles/iter after | Saved | Bytes (+ spent, - freed) |
|---|---:|---:|---|
| (fb5dc2e, the start) | 219541.1 | | |
| M1, M2: ARCTAN is Area: none; LASLI2's drawing of the laser lines is gone | 219492.4 | 48.7 | -11 main RAM (hotm), -1 main RAM (hotx), -124 bank 6 (the cold 6 room) |
| grind (bank 4): PIX1 and PIXEL2 to main RAM, LL118 to the cold 6 pass | 219598.2 | -105.8 | -129 bank 4 (the hot pass), +5 main RAM (hotm), +2 main RAM (hots), +127 bank 6 (the cold 6 room) |
| G7: the copy back keeps to what MVEIT can have changed, for the planet and the sun | 219398.6 | 199.6 | +26 bank 4 (the hot pass) |
| G10: HITCH's first two tests in line at MA26 | 219296.6 | 102.0 | +9 bank 4 (the hot pass) |
| G13: MAL1 sets INF from malct for slots 0-6 | 219276.2 | 20.4 | +22 bank 4 (the hot pass) |
| G14: MA15's copy of the ship's energy moves to MA14 | 219280.2 | -4.0 | 0 |
| C2: PC_ROWS: one pass over the thresholds | 218791.4 | 488.8 | +81 bank 7 |
| F5: F_FRAME skips the calls with nothing to do | 218673.3 | 118.1 | +15 bank 6 (the frame layer's rooms) |
| F3 (its first part): F_FRAME's keep of the zero page unrolled | 218216.5 | 456.8 | +336 bank 6 (the frame layer's rooms) |
| grind (bank 4, for G1): STARS6 to main RAM, BLINE to the cold 6 pass, MAS3 and DKS3 to the cold pass, UNIV to bank 4 | 218027.7 | 188.8 | -242 bank 4 (the hot pass), +39 main RAM (hotm), +1 main RAM (hotx), +125 bank 6 (the cold 6 room), +16 bank 6 (the frame layer's rooms) |
| G1: Dashboard: DIALS is called only when what it shows has changed | 217706.3 | 321.4 | +191 bank 4 (the hot pass) |
| G8: MV45: z -= DELTA in line | 217591.9 | 114.4 | +34 bank 4 (the hot pass) |
| G6: SPS2's A / 10 worked out, without DVID4 | 217477.2 | 114.7 | +14 main RAM (hotm), -2 main RAM (hotx) |
| S2: the stardust's pitch step skipped when \|y_hi\| * BET1 < 256 | 217114.4 | 362.8 | +40 bank 4 (the hot pass) |
| S6: R_STARPLOT: no clip tests for records inside the window | 216931.2 | 183.2 | +23 bank 4 (the hot pass), +2 main RAM (hotm), +17 bank 5 |
| F3: F_FRAME keeps INF alone of the zero page it uses | 216437.5 | 493.7 | -364 bank 6 (the frame layer's rooms) |
| grind (main RAM, for G2): LL120, LL123, LL129 and HLOIN2 to the cold 6 pass; f_enter to the room after bank 6's state | 216457.9 | -20.4 | -150 main RAM (hotm), -54 bank 6 (the cold 6 room), +184 bank 6 (the frame layer's rooms) |
| G3: lv_mul by quarter squares | 216319.0 | 138.9 | +21 bank 4 (the hot pass) |
| grind (bank 4, for G2): LL42F, DV42..DVID4, FAROF..FAROF2 and TIS3..DVIDT to main RAM; T95 to the cold 6 pass | 216367.6 | -48.6 | -137 bank 4 (the hot pass), +102 main RAM (hotm), +1 main RAM (hotx), +33 bank 6 (the cold 6 room) |
| G2: MVS4: MAD with alpha and beta patched in (mv4ma, mv4mb) | 215943.3 | 424.3 | +137 bank 4 (the hot pass), +48 main RAM (hotm) |

G14's +4.0 is the layout's: it removes a load and a store (`LDA INWK+35`, `STA (INF),Y`) from each ship's pass, and
is kept, as a sound change within the layout's noise. Its first form had a fault, which the BBC Master port's soak found in
the Master's G14 (d47cbcf there) and which this port shared: the station's `BEQ MA14+2` landed on G14's new store
into the ship's slot and wrote `SST` (2) as the station's energy. Fixed in 7c2f77d (`ma14k`, the original's
`MA14+2`); see the soak below. M1 and M2 are one commit: M1 alone does not build
(`LASLI`'s `LASLI-1` reaches back into `ARCTAN`'s block).

## Each of the Master's changes

| Id | Here | Why |
|---|---|---|
| B1 | not applicable | The kept rows are `R_MDISCL`/`R`, which only `f_discspans` writes; `fds9` does not empty them: the Master's bug is not here. |
| M1 | applied | `ARCTAN` is `Area: none` (`ACT` stays in the resident block with `SNE`, its 32 bytes at `&07E0` unused). |
| M2 | applied | `LASLI2`'s drawing and the main loop's call gone. |
| M3, M5, M6, M7 | not applicable | No `ylookup`, `BOMBOFF`, `DOVDU19` or `TT224` in the disc version. |
| M4 | not applicable | `SIGHT` (cold 6) has no `H_SIGHT` tail here: it sets `GSIGHT` and `QQ19` in record mode already. |
| Q policy | present | `STY Q` at `MA93`, the reference patch `ma93-q`. |
| D1-D5, X5, X6 | not applicable | The Master's strip painter; this port's disc layer is its own (`gfx-raster_disc.asm`: rows compared in place, whole bytes written from edge lists). |
| F1, F2 | not applicable | The sights and the text go through a query here (`f_wq`, `R_GETW`). |
| G7 | applied | The copy back keeps to what `MVEIT` can have changed, for the planet and the sun (`mal3f`). The parked sun's loop (`MAL3`) is not shortened. |
| S7 | present | This port's stardust (`STL1`) has no non-record machinery. |
| G3 | applied | `lv_mul` by quarter squares (`lv_qs`, reading `QSL`/`QSH` in bank 4). |
| G9, G18 | not applicable | Not in the disc version's code (no `ZEKTRAN` loop; no ADC read in the interrupt of that form). |
| G10, G13, G14 | applied | `HITCH`'s first two tests in line at `MA26`; `INF` from `malct` for slots 0-6 (`K%`'s first page); the energy's copy at `MA14`. |
| F5 | applied | `F_FRAME` skips `f_ships`, `f_dots`, `f_lasers` with nothing to do (`f_lines`' call is patched by the hangar, so it stays). |
| S4 | present | This port's stardust has its own form of it (its multiplies and `MU8`'s work in line in `STL1`). |
| C9 | present | `PF_HOOK` keeps nothing. |
| C10 | dropped | Made and measured: no saving here (below). |
| G1 | applied | This port's form: `EE20` compares `DELTA`, `ALP1`, `ALP2`, `BETA`, `BET1` and the flashing state, and on `MCNT AND 3 = 0` `FSH`, `ASH`, `ENERGY`, `QQ14`, `CABTMP`, `GNTMP`, `ALTIT` and the flashing state, and calls `DIALS` only when one has changed (`COMPAS` alone otherwise on those iterations); `RES2` calls `dialsr`. Harness: `DEAD_AT` (blib.mjs, elib.mjs) scrambles what `DIALS` would have left at `dials9`. |
| G2 | applied | `mv4ma`/`mv4mb` share one tail (`mv4tl`), and the patcher `mv4p` is in main RAM (it runs only when the roll or pitch changes); a `JMP mad2` for `|Q| = 0`. |
| G4 | dropped | No room for a 192-byte table, and the table-free form does not pay: a binary search on `QS(2t) = t^2` (exact against `LL5` for all 65,536 inputs, 86 bytes) takes 352 cycles a call against `LL5`'s 384. |
| G6 | applied | This port's form: `(3i + i DIV 4) DIV 16`, worked out, no table (+12 bytes of main RAM). |
| C2 | applied | `PC_ROWS`: one pass over the thresholds (`PR_TH`). |
| G8 | applied | `MV45`: z -= `DELTA` in line (`mvt1c`, `mv10c`). |
| S3, S1 | present | This port's stardust (`STL1`, one loop) has them in its own form: the pass's multipliers patched in, through its patched quarter squares (`sd_qc`). |
| S2 | applied | The pitch step skipped when `|y_hi| * BET1 < 256` (`stl_tht`, BET1 0-8). |
| C1 | dropped | Records are kept only in deep space here (`F_PFHOLD`); `fhr2` runs 0.003 times an iteration in the gate's run. |
| S6 | applied | `R_SS` bit 7 = clip; `R_STARPLOT` skips the clip tests for records inside the window; `raster_model.py`'s `star_ss` with it. |
| F3 | applied | This port's census: of `&06-&27` only `INF` is kept (the Master kept 20 of its 34); first the keep unrolled. |
| S8 | dropped | No room for 512 bytes of tables. |
| S11 | dropped | +51 bytes of bank 4 for about 70 cycles (1.4 a byte), below what the grind's last bytes cost. |
| G5 | left | `SCAN`'s whole cost is about 330 cycles an iteration in the gate's run; the Master spent 174 bytes for 124. |
| C3 | dropped | Dropped on the Master (slower). |

## The byte grind

Bytes were found as the changes needed them, cheapest first; the predecessor's grinds (8abc490, eb5543e) and this
series' (for G2). Cycles are the gate's figure on the commit against the one before it (so they include page
crossings that moved).

| Commit | Where from | Bytes freed | Where to | Cycles/iter it cost | How |
|---|---|---:|---|---:|---|
| grind (bank 4) | bank 4 | 129 | main RAM, cold 6 | +105.8 | PIX1 and PIXEL2 (side and rear views' stardust) to main RAM, LL118 (ring and chart lines) to cold 6 |
| grind (bank 4, for G1) | bank 4 | 242 | main RAM, cold 6, bank 7 | -188.8 (a saving: `UNIV` read from bank 4) | STARS6 to main RAM, BLINE to cold 6, MAS3 (every 32 iterations) and DKS3 (the pause) to bank 7's cold pass, UNIV into bank 4 |
| F3 | bank 6 (the room after the state, and the frame layer's code) | 364 | | -493.7 (a saving) | f_zkeep and f_zback gone, 32 bytes of f_zsv |
| grind (main RAM, for G2) | main RAM (hotm) | 150 | cold 6 (C6SZ +184: f_enter into the room after the state) | +20.4 | LL120, LL123, LL129, HLOIN2 (called from cold 6 code alone) |
| grind (bank 4, for G2) | bank 4 | 137 | main RAM (102 of the 150), cold 6 (T95) | +48.6 | LL42F, DV42..DVID4, FAROF..FAROF2, TIS3..DVIDT; TT102's "D" key (T95) |

The grind for G2 cost 69 cycles an iteration for 137 bytes of bank 4 (0.5 a byte), and G2 saves 424.3 for its 185
(2.3 a byte): the rule's trade (bytes recovered at a lower rate than the change's) held.

Free bytes before and after (the build's report):

| Region | fb5dc2e | 0a82cbc (the predecessor's tip) | the tip |
|---|---:|---:|---:|
| bank 4, the hot pass | 0 | 26 | 5 |
| bank 4, flight, in all | 30 | 56 | 35 |
| main RAM, flight (hotm; hotx, hotl, hots) | 55; 0, 0, 2 | 6; 2, 0, 0 | 6; 1, 0, 0 |
| bank 6, the cold 6 room (`C6SZ`) | 134 (&1700) | 6 (&1710) | 27 (&17C8) |
| bank 6, after the frame layer's tables | 68 | 9 | 17 |
| bank 6, after the state | 311 | 3 | 175 |
| bank 7, flight (of which the renderer's window) | 482 (279) | 401 (198) | 401 (198) |
| bank 5 | 863 | 846 | 846 |


## Tooling changed with the code

- G1: `DEAD_AT` in `6-harness/blib.mjs` and `elib.mjs` (the registers and temporaries `DIALS` would have left are
  scrambled at `dials9` when it is skipped).
- G6: `test_routines.py` checks `SPS2`.
- S6: `raster_model.py`'s `star_ss` (records outside the window carry bit 7).
- F3: `make fpoison=on` (the Makefile, `_FPOISON`): the poison build.
- `bcompare.mjs --screen` (and `elib.mjs`): two Electron builds' screen buffers hashed and compared at every `MLOOP`.

## Not done, and why

| Id | Why not |
|---|---|
| C10 | Made and measured on G2's first form: +4.1 cycles an iteration (215,983.9 -> 215,988.0). Here the circle's `d = 0` case is 43% of `pms8`'s 1.67 calls an iteration in the gate's run (0.72 against 0.95 through `pcq`), so the three stores it moves cost about as much on that path as they save on the other. Dropped. |
| G4 | No room for the Master's 192-byte table (with its 126 bytes of code, about 1 cycle a byte); the table-free binary search pays 32 cycles a call (NORM about once an iteration). |
| S11 | +51 bytes of bank 4 for about 70 cycles; main RAM, where bank 4's cheapest code would have to go, is full after G2's grind. |
| S8, C1 | See above (no room; records not kept outside deep space). |
| MVS5 | Not one of the plan's: the largest single routine left in the gate's run (about 2,900 cycles an iteration); the Master's older "inline both of MVS5's ADDs" needs about 150 bytes of bank 4. |

## The soak (23 Dec)

elite-agent's player against the released disc, with this port replaying every read
(`6-harness/agentplay/ereplay.mjs`, from the Electron verification: the reference on jsbeeb,
the port on clkh, the game state compared at every `MLOOP`, `--deadregs`). The logs are the
Model B verification's 54 sessions (curious, fair and efficient play; 17 commanders, from
Jameson to Elite and the missions; the chaos overlay's docking, trading, hyperspace, galactic
jumps, mis-jumps, combat, E.C.M., bombs, escape pods, deaths, the sun, scooping, the charts,
the docked screens and the disc menu's saves) and six new ones played for this soak
(efficient, curious with deaths and escape pods, nomission, fair, nosave). Logs that start
from a saved disc (`mode load`) cannot be replayed into the Electron, so no career was
continued from a save.

- **Setup.** fb5dc2e, unchanged, replays two logs clean (a short Model B log and a new
  4-minute session); the negative control (`--control`: the port alone gets no keys at one
  read) diverges.
- **Coverage.** 59 sessions, 871,074 iterations compared (about 1,400 game minutes): 39 on
  351b0d6 (606,547), and 20 on 7c2f77d (264,527) after the fix below. The two builds differ
  only in the station's branch. The machine was shared, so most of the soak ran one job at a
  time.
- **Screens.** With `ELKSCREEN=1`, both screen buffers are hashed at every `MLOOP` and the
  hashes compared between fb5dc2e and the tip: identical over two sessions (2,780 and 17,299
  iterations: the views, charts, docked screens, missiles, E.C.M., bombs and pods).
- **Found and fixed (the back-port's).** G14's `MA14+2` (above). The soak's sessions never hit
  the station (any session that did would have diverged). The fault was brought over from the
  Master's fix, and `6-harness/agentplay/repro/ma14-station-energy.jsonl`, made by hand,
  reproduces it: launch, look back, fire the rear beam laser at the station. It diverges at
  iteration 20 in `K%` slot 1's energy (the original 240, the port 2) on G14's commit and on
  351b0d6. G13, fb5dc2e and 7c2f77d replay clean.
- **Not the back-port's.** Five logs diverge at the same iteration on fb5dc2e as on the tip
  (and as in the Electron verification): `t-freeze`, `t-elite`, `t-eliteok`, `t2-soak-deadly`
  and `t2-soak-equipped`. In each, the chaos overlay's pause presses `B`, which turns on the
  Bitstik. The main loop then reads the speed from ADC channel 3 (`OSBYTE 128`): the Model B
  has an ADC, the Electron does not, so the speed differs (`DELTA` 32 against 40). This is
  the platform, not the port. One new session (nomission, the deadly commander) reported a
  hang after an escape pod launch on fb5dc2e and on the tip alike: more than the 30 emulated
  seconds that ereplay allows without a read. With `HANG_SECS=300`, both builds replay it
  clean through and past that point (and the whole session on the tip), so the rest of the
  soak used 300.

