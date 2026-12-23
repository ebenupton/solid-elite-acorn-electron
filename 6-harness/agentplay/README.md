# agentplay: the original and the port, played side by side by elite-agent

agentplay has [elite-agent](https://github.com/8bitkick/elite-agent) play the released BBC
Micro disc Elite (the gate's reference, `4-reference-binaries/sth`, with the gate's patches)
while the Model B port replays the same inputs at the same reads. It compares the two
machines' game state at every main-loop iteration, and their dashboards byte for byte. It
reports the first divergence, with the input log that reproduces it, and catches crashes,
hangs, BRKs, page `&0D` writes and differing save files.

It is the Master port's agentplay (`master/tools/agentplay` in that repository), for
`blib.mjs`'s Model B machines. It runs headless on jsbeeb, as the rest of `6-harness`.

## Quick start

```sh
git clone https://github.com/8bitkick/elite-agent ~/elite-agent      # the player (C): read only, its main branch
make                                                                  # 3-assembled-output: the port
sh 6-harness/agentplay/build.sh                                       # 6-harness/work/agentplay/agentd
node 6-harness/agentplay/agentplay.mjs --out 6-harness/work/agentplay/s1 --minutes 10 --seed 1 --mode curious
node 6-harness/agentplay/replay.mjs --run 6-harness/work/agentplay/s1     # the same session again, without the agent
node 6-harness/agentplay/campaign.mjs --out 6-harness/work/agentplay/soak --jobs 2
node 6-harness/agentplay/coverage.mjs 6-harness/work/agentplay/soak [--cand]
```

The reference is `4-reference-binaries/sth/build.json` and the candidate
`3-assembled-output/build.json`; `--ref`/`--cand` take other build.json files.

## How it works

**The agent.** elite-agent's player (`cplayer/`) is C. Once per 50 Hz frame it reads the
machine's 32 KB of main RAM and presses keys. `agentd.c` links the player without
elite-agent's emulator and speaks a pipe protocol (`agent.mjs`). The harness sends the
reference's RAM each frame; agentd answers with key changes, log lines and journal events.
The player knows the disc version, but as Mark Moxon's flicker-free build: twelve of the
addresses it reads differ in the release (the commander block from `QQ8` on, the
configuration bytes, `tek`, `QQ29`), and it recognises that build's code bytes, not the
release's. So `build.sh` makes the release's address table from its symbols
(`gen-ev.mjs`, into the build directory) and agentd sets it as the player's version, on a
Model B, without the player looking. Nothing in the elite-agent checkout is changed. The
player plays the disc version with the keys (no joystick). It never sees the port.

**Inputs at the read, not the frame.** The input model is `blib.mjs`'s: keys are never
pressed on the emulated keyboard; each read the game makes is answered. `lib.mjs` numbers
the reads ("polls"):

- `k`, at `DOKEY`, once an iteration: the keys held for the iteration. `DKS4`'s tests of
  single keys (at `DKS4+17`) and `DK4`'s `RDKEY` (the port's at `Rd2`) answer from it;
- `w`, `RDKEY` from anywhere else: a key wait (`t`, `t2` with `TT217`'s caller, the title
  screens, `PAUSE2`, the pause loop `FREEZE`);
- `d`, `DKS4` for CTRL, from the hyperspace routines;
- `c`, `OSRDCH`, which only `OSWORD 0` calls, from `MT26` (a commander's name in the disc
  menu, a system's name in the chart's search): the next character typed. The call is
  answered without running it, and `OSWORD 0` echoes the character through the game's
  `WRCHV` handler as it would a key. The characters are the keys that go down from the
  line's first read on (the agent's, or the chaos overlay's), as ASCII.

The reference answers each read from the agent's keys, and queues the answer with the
routine that made the read. The candidate takes the queue read for read; at a read the
reference hasn't made yet it stops at that instruction and waits. The kind and routine of
every read must match (a routine's cold body `name_C` and an overlay's copy `name_O` count
as `name`), which checks control flow.

The rest of blib's determinism measures are kept: the laser pulse counted per pass of `M%`,
the sound off from `TT170`, the reference's patches (`ma93-q`, `ee51-c`, `mv8-half`), the
candidate's boot leftovers seeded from the reference at `TT170`, and the filing system's
bytes: a compared byte the MOS, DFS or the NMI handler wrote is left out of the comparison
until the game writes it, and is set to 0 (above page 0) at each `MLOOP` and pass of `M%`,
and also at each call of `DIALS`: a launch draws the dashboard before the first pass of
`M%`, its altitude from `ALTIT` (`&0FD1`, in `WP`), where the ship file's load has just left
a byte of the disc's catalogue, another on each build's disc. The bytes zeroed are kept, and
put back at the next filing-system call (`OSFILE`, `OSCLI`, `OSFIND`, `OSGBPB`, `OSBGET`,
`OSBPUT`, `OSARGS`, `OSWORD &7F`) if the game has not written them since: they are DFS's
catalogue, which DFS writes back to the disc when it saves a file.

**Game state.** At every `MLOOP` both machines' state is snapshotted with blib's regions
(zero page, `UP`, the `K%` slots and line heap, `WP`, `NA%`) and compared with the gate's
`--loose` exclusions (`--strict` for none). The first difference is reported field by
field; ship-slot bytes are named by slot and `INWK` field.

**The dashboard** (`observe.mjs`). The port's dashboard is the original's mode 5 image,
drawn by the same code, at `&7000` (`PANEL%`) rather than `&7800`. So at every `MLOOP` in
flight the two are compared byte for byte, and a difference is reported by part (left
dials, scanner and compass, right dials) with the character cells.

**Other checks:**

- **BRKs:** every BRK instruction run once the game has started, with where it was and the
  error after it. A filing-system or OS error (a BRK in a ROM, on the stack page, in the
  MOS) must come in both machines at the same read (else `brk-mismatch`); a BRK in Elite's
  code (main RAM or its sideways RAM banks) is a finding; the same one 20 times ends the
  session.
- **Page &0D writes** by the candidate's game code.
- **Hangs:** no read and no iteration for 30 emulated seconds (`HANG_SECS`); both at the same
  read is `hang-both`, the original's own behaviour (an empty drive), not a port finding.
- **Crashes:** the PC in page 0 or 1.
- **No start:** a session in which the reference never reached its first input read (a disc
  that does not boot), or the candidate never reached one the reference made, is `no-start`,
  not a clean session that compared nothing.
- **Save files:** after every disc access (`SVE`), once both machines are past the next
  `MLOOP`, and at the end, the commander files (directory `E`) on the two discs must match,
  catalogue and bytes, and each disc's own files (the game's) must be as they were at the
  start (`disc-integrity`). When the reference's disc alone has lost its own files, the
  finding is `orig-disc-lost`, the original's own behaviour, not a port finding (see
  `orig-catalogue-after-death.jsonl` under Repros): a save after a death writes back the
  catalogue the game had overwritten, and the reference's next `R.D.CODE` fails, so the
  control-flow difference that follows (or the reference's disc error) is `orig-disc-lost`
  too, and the session ends there.
- **Coverage:** whole-code coverage by program (the flight and docked programs share
  addresses), labels as `flight:NAME`, `docked:NAME`, and for the port its renderer banks,
  `bank5:NAME`, `bank6:NAME`; the routines entered (`ROUTINES`) and the features reached
  (`session.mjs`'s `features`: fuel and cargo scooped, pod, bomb, galaxies, witchspace,
  missiles, E.C.M., the docking computer, the missions' `TP`, the sun, the station and the
  planet close, Thargoids, Thargons, the Constrictor).

**Play styles** (`styles.mjs`): `--commander` (`jameson`, `trader`, `equipped`, `rich`,
`deadly`, `mission2`, `debrief1`, `galaxy3`, `debrief2`, `wanted`), patched into `NA%` with
its checksum at the first `QU5`; `--mode` (`efficient`, `curious`, `fair`, `nosave`,
`nomission`, `load`, which loads CLAUDE from a disc a session saved: `--refdisc`,
`--canddisc`); `--chaos`, a seeded overlay of keys and pokes for what the agent rarely does
(E.C.M., the energy bomb, the escape pod, the views, missiles, the galactic hyperdrive and
`ghypfill`, hyperspace, mis-jumps (`misjump`: the author names on in the pause, then CTRL
held through a jump), in-system jumps, the docking computer, the charts, the pause, the sun
put just ahead (`sun`), the parked sun (the station holding its slot) put just ahead
(`sunpark`; in the reference, the patch's region `SUNPK`), drained shields, heat, an empty tank, cargo canisters put under the
nose (`scoop`, from 48 below and 128 ahead; `scoopnow`, inside the scoop test at once;
`scoophold`, the same with the hold emptied first: the agent trades with a full hold, and a
canister scooped into a full hold is destroyed; only a canister that is not exploding, as
the agent shoots them, so the canisters a session's kills leave set how many it scoops); docked, from the Status screen,
`disc` (the disc menu: catalogue, a failed load, a failed delete, saves, deletes, bad drives,
names over-deleted) and `docked` (market, data, inventory, charts with the cursor and the
search, equipment, sales)); `--seed`, RAND at `TT170` and the overlay's seed. All of it goes
through the input log, so every session replays exactly.

**Dead registers.** `--deadregs` runs the candidate as the gate's comparison does
(`blib.mjs`'s `DEAD_AFTER`): at the return from each routine listed, the registers and
flags the port claims dead there are scrambled, so a read of any of them diverges;
`summary.json` counts the scrambles by routine (`deadRegs`). Campaigns pass it on
(`campaign.mjs --deadregs`). Among the routines counted are the port's sun parking
(`SUNUP`, `SUNSC`, `SUNBK`, `SUNLAU`), `MV40` and `PTCLS`; in the reference, the fourth
patch's `keepRand` restores and its `MV40` sites are counted as they run (`ref:site:`
events), and the campaign's summary lists all of them.

**Plans** (`campaign.mjs --plan`): `soak` (the default: every commander in curious play,
the chaos overlay, then loads from the discs saved), `publish` (before a release, run with
`--deadregs` and two jobs: the sun's parking with `sunpark`, fights and explosions, visible
suns, the charts, the docked screens and the disc menu, deaths and hyperspace, the docking
computer, and a load; about 275 game minutes) and `quick`.

**Workarounds.** `--workaround inbay` (candidate only, at run time; the port's source is not
changed) plays on past the death bug of a build whose flight code has `INBAY` in main RAM:
after a death, `INBAY`'s `*LOAD` of the docked code returns into the docked code's main RAM
part, a BRK, and the BRK handler hangs; the workaround sends the candidate to the docked
`INBAY`'s `JMP SCRAM` at `&801D`, where the original's `INBAY` returned. Each use is a
`workaround` event, and `summary.json` counts them. Campaigns pass it on (`campaign.mjs
--workaround inbay`), and replays take it from the log's header (`--workaround none` to
turn it off).

## Files a session writes

`config.json`, `inputs.jsonl` (a header with the builds and their hashes, then every read
with a key down or a character, chaos actions and pokes, and an end record), `agent.log`,
`journal.jsonl`, `events.jsonl`, `summary.json` (iterations compared, the divergence,
findings, routine counts, features, the dashboard's checks, save-file checks, the final
state), `coverage-ref.json`, `coverage-cand.json`, screenshots (`*-ref.png`, `*-cand.png`),
and with `--savediscs` both discs as the game left them.

## The Electron candidate: ereplay.mjs

`ereplay.mjs` replays a Model B agentplay log against an Electron build (`"machine":
"electron"` in its build.json): the reference is lib.mjs's machine on jsbeeb, as agentplay
runs it, and the candidate is `elib.mjs`'s on clkh. agentplay itself cannot run it (its
machines are jsbeeb's).

```sh
node 6-harness/agentplay/ereplay.mjs --log DIR/inputs.jsonl [--cand 3-assembled-output/build.json]
     [--until N] [--deadregs] [--keepgoing N] [--refpatch FILE|none] [--strict] [--out DIR] [--control P]
```

Both machines number their reads as lib.mjs does (`k`, `w` with the pause loop `FREEZE`'s,
`d`, `c`) and answer each from the log by its number. The candidate's read N must be the
same kind, from the same routine, as the reference's read N. The rest is session.mjs's:
RAND from the header's seed at `TT170`, the header's commander patched at the first `QU5`,
the log's chaos pokes at their iterations, the reference's patches with the candidate's
`sunref.json`, the boot leftovers seeded, the filing system's bytes, and the `--loose`
exclusions. On the candidate, `OSRDCH` is answered at `&FFE0` without running it: A holds
the character and `RDCHV` points at an `RTS` in the MOS for that one call, because clkh
cannot set the PC. The reference also checks that it reproduces the log, every logged read
at the same number, kind, routine and iteration.

The tool reports the first divergence with its fields, control-flow differences, BRKs (the
reference's own, and each entry of the candidate's `BRBR` and `MEBRK`, which must match),
hangs and crashes. It runs to the log's end record, or to iteration N with `--until N`.
`--control P` is the negative control: the candidate alone gets no keys at read P, and the
replay must fail there. It does not compare the dashboard or the save files, and it does not
take logs that start from a saved disc (`mode load`). It does not apply workarounds. It runs
at about 5 game minutes per wall minute.

`ELKSCREEN=1` writes `OUT/screens.txt`, the candidate's two screen buffers (`&3000-&7FFF`)
hashed at every `MLOOP` (elib's `opts.screen`, as `bcompare.mjs --screen`), so two Electron
builds that should draw the same can be compared over a log: replay it into each and compare
the two files. (`ELKCOV`, `ELKCOVBOOT` and `HANGHIST` come from the Electron verification's
tree and need its clkh, with the `covon`, `covboot` and `hist` commands, which this
repository's clkh does not have.)

## Repros

`replay.mjs --run DIR` (or `--log inputs.jsonl --out DIR`) plays a log into both machines
again, without the agent, from boot. `--until N` stops after iteration N, `--trace A,B`
writes every labelled routine each machine enters in iterations A to B, `--cut N --save
FILE` writes the log cut short (a minimal repro), and `--cand build.json` tries another
build against the same inputs. A replay refuses a header build that has changed since the
log was recorded.

`repro/` holds the input logs of the port bugs found, cut short after the finding:
`inbay-death.jsonl` (a death at iteration 170 of a session with the sun put close: the
candidate's BRK at `INBAY+7` and its hang in `BRBR1`), which replays with
`replay.mjs --log 6-harness/agentplay/repro/inbay-death.jsonl --out DIR --cand
3-assembled-output/build.json --workaround none`.
`orig-catalogue-after-death.jsonl` is the original's, not the port's: after a death, the
game writes over `WP` (the title screen, its workspaces), where `CATD` left DFS's catalogue, and a save before
the next launch (whose `TT110` calls `CATD` again) writes that catalogue back, so the
reference's disc loses its files and its next `R.D.CODE` fails with "Bad command"; the
port's disc keeps its files (about 25 game minutes to replay).
`ma14-station-energy.jsonl` is the Electron port's, made by hand for `ereplay.mjs`: the miner
commander launches, looks back and fires the rear beam laser at the station. With the BBC
Master port's G14 as first brought over (e911bcb), `BEQ MA14+2` (the station hit) landed on
G14's store into the ship's slot, which wrote `SST` (2) as the station's energy: the
candidate diverges at iteration 20 in `K%` slot 1's energy (the original 240). It replays
with `ereplay.mjs --log 6-harness/agentplay/repro/ma14-station-energy.jsonl --deadregs`
(clean from the fix on; fb5dc2e and G13 are clean too).
