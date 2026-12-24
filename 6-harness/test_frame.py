#!/usr/bin/env python3
"""The test of bank 6, the filled renderer's frame layer (docs/renderer.md).

    python3 6-harness/test_frame.py [--png DIR] [--nobuild]

Port (Model B): builds banks 5 and 6 (2-build-files/bank5.py and bank6.py;
the game must have been built, for the symbols they read and the flight
code's images) and runs them on py65's NMOS 6502 (the Model B's) with:

  * main RAM: the resident block A (the far calls, from the loader's
    image), the circle engine's table (GLUE.bin at GLUE%), the loader's bank
    numbers (and each bank's copy of them in its common block, as the
    loader writes them) and the game's variables;
  * &8000-&BFFF paged by writes to ROMSEL (elite-map.asm's: the Electron's
    &FE05): the flight code's home
    bank (D.CODEH, with a blueprint set, D.MOx, in its slot), bank 5,
    bank 6, or the flight code's cold bank (D.CODEC, with the disc layer's
    painter in its window);
    the MOS ROM (its font) at &C000;
  * the ships recorded by the game's own LL9 (H_LL42, S_SHIP, L_REC:
    F_SHIP), and every other entry called as the game calls it, LDX #n :
    JSR GCALL (the common block's) from main RAM with the home bank paged;
    the frame runs LL9's part 6 on (LL42F) and PTCLS (PTCLR) in the home
    bank through the common block's C_HOME.

It records synthetic frames (ships placed and turned, one firing at us and
one exploding; the sun and the planet as discs, a distant ship,
stars, text, the sights and our laser beams) and checks that:

  * every bank 6 entry writes nothing but the renderer's zero page (&06-&27,
    the frame layer's &D2-&E1), the stack page, the screen buffers, the
    mailbox and the shared variables (MBOX, GVARS on), the far
    calls' own bytes, &F4, ROMSEL and banks 5 and 6 (and F_FRAME, which runs
    game code, also the game's zero page and page 1, XX3); that the zero
    page is as it was after every call, but for the drawing's temporaries
    after F_FRAME (the frame keeps the rest: f_zsv, f_gkeep); that Y is kept
    and the caller's bank paged back;
  * the first frame enters space mode, copies buffer 1's border to buffer 0
    and draws buffer 0 (buffer 1 on show), and queues the flip; the next
    draws buffer 1;
  * the frame drew what was recorded: the sun's colour at its centre, every
    ship's centre filled, the last ship's vertices projected where they
    should be, the text's glyphs, the sights, the explosion's particles
    (with XX19 left by the game at another ship's heap, in another page);
  * a buffer's next frame repairs it exactly: buffer 0 after scene A, then
    scene C is byte for byte buffer 0 after scene C alone (on a fresh
    machine), the text included (the text map, incremental per buffer);
  * the disc layer (gfx-frame.asm's f_ddraw, with its painter in the flight
    code's bank 7, gfx-raster_disc.asm and gfx-raster_disc2.asm) against a
    model of it: the bigger disc in front, the smaller behind it, the planet's
    surface (circle records as gfx-merid.asm's pc_circ makes them, from
    6-harness/planet_caps.py) as PC_ROWS has its rows (that model's rows,
    pixel for pixel); and over sequences of frames, each buffer's frame byte
    for byte the same as the scene drawn on a fresh machine.

Writes frame PNGs (4x, CMYK) to --png DIR (default 3-assembled-output) to be
looked at. Exit status 0 only if every check passes.
"""
import math, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
OUT = os.path.join(REPO, '3-assembled-output')
BEEBASM = os.environ.get('BEEBASM', 'beebasm')
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(REPO, '2-build-files'))

ROMSEL = 0xFE30                                  # (main() sets elite-map.asm's)
HOME = 4                                         # the banks (the loader finds
RBANK, FBANK, COLD = 5, 6, 7                     # them; any distinct numbers)
BPSLOT = SETF = None                             # (elite-map.asm: Mem sets them)
STUB = None                                      # where the test's caller runs: after
                                                 # the hot pass's last container, or in
                                                 # page &0D (main())
FG = ['F_INIT', 'F_DIRECT', 'F_FRAME', 'F_SHIP', 'F_LINE', 'F_PDOT', 'F_PLANET', 'F_SHPPT',
      'F_CHAR', 'F_DELCHAR', 'F_CLRTEXT', 'F_GUN', 'F_HANG0', 'F_HANGAR', 'F_CLOUD', 'F_SETLD', 'F_PFHOLD',
      'F_DCHAR']
# the drawing's temporaries, which game code the frame runs may leave changed
# (blib.mjs's DRAW_EXCLUDE): name, length
DRAWTMP = [('SC', 2), ('T1', 1), ('P', 3), ('Q', 1), ('R', 1), ('S', 1), ('T', 1), ('U', 1), ('XX15', 6),
           ('XX12', 6), ('K', 4), ('K2', 4), ('K3', 14), ('K4', 2), ('K5', 4), ('K6', 5), ('XX16', 18),
           ('XX0', 2), ('XX', 2), ('YY', 2), ('XSAV', 1), ('YSAV', 1), ('XX17', 1), ('XX13', 1), ('CNT', 1),
           ('CNT2', 1), ('STP', 1), ('XX4', 1), ('XX20', 1), ('ZZ', 1), ('V', 2), ('XX14', 1), ('SWAP', 1),
           ('XX18', 4), ('XX19', 2)]
FAILS = []


def check(cond, what):
    print(('  ok   ' if cond else '  FAIL ') + what)
    if not cond:
        FAILS.append(what)


def syms_of(name):
    t = open(os.path.join(OUT, name + '-symbols.txt')).read()
    return {k: int(v) for k, v in re.findall(r"'([^']+)':(-?\d+)L?", t)}


def consts():
    """elite-map.asm's constants, bank6-game.asm's (the game's),
    gfx-faces.asm's and gfx-rws.asm's (BeebAsm's symbol dump has labels only)"""
    out = {}
    ms = os.path.join(REPO, '1-source-files', 'main-sources')
    for f in (os.path.join(ms, 'elite-map.asm'), os.path.join(OUT, 'bank6-game.asm'),
              os.path.join(ms, 'gfx-faces.asm'), os.path.join(ms, 'gfx-rws.asm'),
              os.path.join(OUT, 'common-entry.asm')):   # (the common block's labels)
        for l in open(f, encoding='latin-1'):
            for st in l.split('\\')[0].split(':'):
                m = re.match(r'^\s*([A-Za-z_][\w%]*)\s*=\s*(.+)$', st)
                if m:
                    e = re.sub(r'&([0-9A-Fa-f]+)', r'0x\1', m.group(2)).strip()
                    try:
                        out[m.group(1)] = eval(e, {}, dict(out))
                    except Exception:
                        pass
    return out


def build():
    for tool in ('bank5.py', 'bank6.py'):
        r = subprocess.run([sys.executable, os.path.join(REPO, '2-build-files', tool), BEEBASM],
                           capture_output=True, text=True)
        if r.returncode:
            print(r.stdout, r.stderr)
            raise SystemExit('%s failed' % tool)
        print(r.stdout.strip())


class Mem:
    """64K with &8000-&BFFF paged by ROMSEL, and a write guard"""

    def __init__(self, S):
        self.main = bytearray(0x10000)
        self.fcsize = S['FCSLOT_SIZE']
        global BPSLOT, SETF
        from test_routines import map_constants, main_part
        mc = map_constants()
        BPSLOT, SETF = mc['BPSLOT%'], mc['SETF%']
        cold = open(os.path.join(OUT, 'D.CODEC.bin'), 'rb').read()
        home = open(os.path.join(OUT, 'D.CODEH.bin'), 'rb').read()
        r5 = open(os.path.join(OUT, 'BANK5.bin'), 'rb').read()   # (the bank's end: the row
        self.banks = {HOME: bytearray(home + bytes(0x4000 - len(home))),   # runs before it,
                      RBANK: bytearray(bytes(0x4000 - len(r5)) + r5),     # F_INIT's R_INIT makes)
                      FBANK: bytearray(open(os.path.join(OUT, 'BANK6.bin'), 'rb').read()),
                      COLD: bytearray(cold + bytes(0x4000 - len(cold)))}
        os_rom = os.path.join(HERE, 'node_modules', 'jsbeeb', 'public', 'roms', 'os.rom')
        self.main[0xC000:0x10000] = open(os_rom, 'rb').read()[:0x4000]
        miss = open(os.path.join(OUT, 'MISSILE.bin'), 'rb').read()
        self.main[S['MISSILE%']:S['MISSILE%'] + len(miss)] = miss
        for n in range(512):                     # (the quarter squares, as the
            q = n * n // 4                       # loader makes them)
            self.banks[HOME][mc['QSL'] - 0x8000 + n] = q & 255
            self.banks[HOME][mc['QSH'] - 0x8000 + n] = q >> 8
        for a, d in main_part(self.banks[HOME], mc):   # (the main RAM part, as PCLI)
            self.main[a:a + len(d)] = d
        self.sel = HOME
        ld = S['loader']                         # the resident block A (the far
        lb = open(os.path.join(OUT, 'ELITE4.bin'), 'rb').read()   # calls), as the loader
        self.main[0x400:0x800] = lb[ld['RESAcode'] - 0x1900:ld['RESAcode'] - 0x1900 + 0x400]   # puts it
        g = open(os.path.join(OUT, 'GLUE.bin'), 'rb').read()
        self.main[S['GLUE%']:S['GLUE%'] + len(g)] = g
        for b, bank in self.banks.items():       # (the common block's bank numbers, as
            bank[S['CB7'] - 0x8000:S['CB7'] - 0x8000 + 4] = bytes([COLD, FBANK, RBANK, HOME])   # the loader sets
            bank[S['CBME'] - 0x8000] = b         # them in each bank's copy), and the
        b5 = syms_of('bank5')                    # page of each bank's entries (CBPG)
        for b, pg in ((HOME, 0x80), (RBANK, b5['RJT'] >> 8), (FBANK, S['FJT%'] >> 8), (COLD, S['COMMON_END%'] >> 8)):
            self.banks[b][S['CBPG'] - 0x8000] = pg
        ok = bytearray(0x10000)                  # the write guard's allowed bytes
        for lo, hi in ((0x06, 0x28), (0xD2, 0xE2), (0xF4, 0xF5), (0x100, 0x200), (S['BUF0'], S['BUF0'] + 2 * SCRSZ),
                       (S['MBOX'], S['MBOX'] + 0xA0), (S['GVARS'], S['VEC']),
                       (ld['fA'], ld['fA'] + 5), (ld['fpj'] + 1, ld['fpj'] + 3)):
            ok[lo:hi] = b'\1' * (hi - lo)
        self.ok = ok
        game = bytearray(ok)                     # game code (LL9, and what the
                                                 # frame runs) also writes the
        gsht = syms_of('flight')['GSHT']
        for lo, hi in ((0, 0x100), (0x300, 0x400), (0x900, 0xD00),   # game's zero
                       (mc['PROGM%'], mc['PROGM_END%']), (gsht, gsht + 3),
                       (mc['PFVA%'], mc['GLUE%'])):
            game[lo:hi] = b'\1' * (hi - lo)     # page, UP, K%, the main RAM part and
                                                 # SHAND's workspace (GSHT, with it in
                                                 # another main RAM part)
        self.okgame = game
        self.guard = ok
        self.bad = []
        self.nmain = 0                           # main RAM accesses (counted)

    def blueprints(self, name):
        """the blueprint set D.MOx into the home bank's slot, and its face
        lists, after the slot's pages, into bank 6's (as PCLI, then LOMOD's
        F_SETLD, do; elite-shipset.asm)"""
        d = open(os.path.join(OUT, 'D.MO%s.bin' % name), 'rb').read()
        n = SETF - BPSLOT
        self.banks[HOME][BPSLOT - 0x8000:SETF - 0x8000] = d[:n]
        fcslot = 0xBFC0 - self.fcsize
        self.banks[FBANK][fcslot - 0x8000:fcslot - 0x8000 + self.fcsize] = d[n:n + self.fcsize].ljust(self.fcsize, b'\0')

    def __getitem__(self, a):
        if 0x8000 <= a < 0xC000:
            return self.banks[self.sel][a - 0x8000]
        if a < 0x8000:
            self.nmain += 1                      # (main RAM: 1 MHz on the Electron)
        return self.main[a]

    def __setitem__(self, a, v):
        if 0x8000 <= a < 0xC000:
            self.banks[self.sel][a - 0x8000] = v
            return
        if a < 0x8000:
            self.nmain += 1
        if a == ROMSEL:
            self.sel = v & 15
            return
        if not self.guard[a]:
            self.bad.append(a)
        if a < 0xC000:
            self.main[a] = v


class Machine:
    def __init__(self):
        from py65.devices.mpu6502 import MPU
        self.S = dict(consts())
        self.S.update(syms_of('bank6'))
        self.S['loader'] = syms_of('loader')
        self.F = syms_of('flight')
        self.mem = Mem(self.S)
        S, m = self.S, self.mem.main
        m[S['loader']['BANK5']], m[S['loader']['BANK6']] = RBANK, FBANK
        m[S['loader']['BANK7']] = COLD
        m[S['loader']['BANK4']] = HOME
        self.tmp = set()                         # the drawing's temporaries
        for n, k in DRAWTMP:
            self.tmp.update(range(self.F[n], self.F[n] + k))
        m[0xF4] = HOME
        self.mpu = MPU(memory=self.mem)
        self.cycles = {}
        self.mains = {}

    def __getitem__(self, name):
        return self.mem.main[self.S[name]]

    def __setitem__(self, name, v):
        self.mem.main[self.S[name]] = v & 255

    def poke(self, a, v):
        self.mem.main[a] = v & 255

    def put16(self, name, v, off=0):
        a = self.S[name] + off
        self.mem.main[a], self.mem.main[a + 1] = v & 255, (v >> 8) & 255

    def call(self, entry, a=0, y=0, maxcyc=40_000_000, c=0, watch=None):
        """LDX #FG_n : JSR GCALL : (stop) from main RAM, the home bank paged
        (watch: a bank 6 address, whose runs are counted in self.watched)"""
        n = (self.S['FJT%'] & 255) + 3 * FG.index(entry)   # (FG_n: elite-map.asm)
        mpu, mem = self.mpu, self.mem
        g = self.S['GCALL']
        code = [0xA2, n, 0x20, g & 255, g >> 8]
        mem.main[STUB:STUB + 5] = bytes(code)
        zp = bytes(mem.main[0:0x100])
        mem.bad = []
        mem.guard = mem.okgame if entry == 'F_FRAME' else mem.ok
        mpu.a, mpu.x, mpu.y, mpu.p, mpu.sp = a & 255, 0x55, y & 255, 0x24 | (c & 1), 0xFF
        mpu.pc = STUB
        c0 = mpu.processorCycles
        n0 = mem.nmain
        step = mpu.step
        end = STUB + 5
        self.watched = 0
        while mpu.pc != end:
            step()
            if mpu.pc == watch and mem.sel == FBANK:
                self.watched += 1
            if mpu.processorCycles - c0 > maxcyc:
                raise RuntimeError('runaway in %s at &%04X' % (entry, mpu.pc))
        cyc = mpu.processorCycles - c0
        self.cycles.setdefault(entry, []).append(cyc)
        self.mains.setdefault(entry, []).append(mem.nmain - n0)
        if mem.bad:
            FAILS.append('%s wrote outside its areas: %s' % (entry, ' '.join('&%04X' % b for b in sorted(set(mem.bad))[:12])))
            print('  FAIL', FAILS[-1])
        zd = [i for i in range(256) if mem.main[i] != zp[i] and i not in (0xF4,) and
              not (entry == 'F_FRAME' and i in self.tmp)]
        if zd:
            FAILS.append('%s left zero page changed: %s' % (entry, ' '.join('&%02X' % i for i in zd[:12])))
            print('  FAIL', FAILS[-1])
        if mem.sel != HOME or mem.main[0xF4] != HOME:
            FAILS.append('%s did not page the home bank back' % entry)
            print('  FAIL', FAILS[-1])
        if mpu.y != y & 255:
            FAILS.append('%s did not keep Y' % entry)
            print('  FAIL', FAILS[-1])
        return cyc

    def gcall_at(self, start, n, maxcyc=2_000_000):
        """run the n bytes of code at start (main RAM), the home bank paged"""
        mpu, mem = self.mpu, self.mem
        mem.bad = []
        mem.guard = mem.okgame
        mpu.p, mpu.sp = 0x24, 0xFF
        mpu.pc = start
        c0 = mpu.processorCycles
        while mpu.pc != start + n:
            mpu.step()
            if mpu.processorCycles - c0 > maxcyc:
                raise RuntimeError('runaway at &%04X' % mpu.pc)
        return mpu.processorCycles - c0

    def gcall(self, addr, maxcyc=2_000_000):
        """JSR addr (game code in the home bank) from main RAM, the home bank
        paged, with the game's write guard; returns the cycles"""
        mpu, mem = self.mpu, self.mem
        mem.main[STUB:STUB + 3] = bytes([0x20, addr & 255, addr >> 8])
        mem.bad = []
        mem.guard = mem.okgame
        mpu.p, mpu.sp = 0x24, 0xFF
        mpu.pc = STUB
        c0 = mpu.processorCycles
        while mpu.pc != STUB + 3:
            mpu.step()
            if mpu.processorCycles - c0 > maxcyc:
                raise RuntimeError('runaway in &%04X at &%04X' % (addr, mpu.pc))
        if mem.bad:
            FAILS.append('game code &%04X wrote outside its areas: %s' % (addr, ' '.join('&%04X' % b for b in sorted(set(mem.bad))[:12])))
            print('  FAIL', FAILS[-1])
        if mem.sel != HOME or mem.main[0xF4] != HOME:
            FAILS.append('game code &%04X did not page the home bank back' % addr)
            print('  FAIL', FAILS[-1])
        return mpu.processorCycles - c0

    def planet(self):
        """the hooks' record of the sun or the planet (CIRCLE's H_CIRC, SUN)"""
        self.call('F_PLANET')

    def vsync(self):
        """the vertical sync interrupt's part: show the pending buffer"""
        if self['GFLIP']:
            self['GFRONT'] = self['GPEND']
            self['GFLIP'] = 0

    def buffer(self, b):
        base = self.S['BUF0'] if b == 0 else self.S['SCREEN%']
        return bytes(self.mem.main[base:base + SCRSZ])


# ---------------------------------------------------------------------------
# Screens

SCRSZ = 0x2800                                   # a buffer: a whole MODE 5 screen


def addr(x, y):
    """game pixel (x, y)'s byte in a buffer: MODE 5 pixel x >> 1, in cells 4-35
    of character rows 0-23 (raster_model.py's geometry)"""
    return (y >> 3) * 320 + 32 + (y & 7) + (x >> 3) * 8


def pixel(buf, x, y):
    b = buf[addr(x, y)]
    p = (x >> 1) & 3
    return ((b >> (7 - p)) & 1) << 1 | ((b >> (3 - p)) & 1)


PAL = [(0, 0, 0), (0, 255, 255), (255, 0, 255), (255, 255, 0)]   # black, cyan, magenta, yellow


def png(buf, path, scale=4):
    from PIL import Image
    im = Image.new('RGB', (256, 192))
    px = im.load()
    for y in range(192):
        for x in range(256):
            px[x, y] = PAL[pixel(buf, x, y)]
    im.resize((256 * scale, 192 * scale), Image.NEAREST).save(path)


def border(m):
    """what TTX66 leaves on buffer 1: its window black, its border (line 0,
    pixels 0-1 and 254-255 of every line); buffer 0 holds garbage (a disc
    command has used it: F_INIT marks it so)"""
    import random
    rnd = random.Random(7)
    base0, base1 = m.S['BUF0'], m.S['SCREEN%']
    for a in range(24 * 320):                    # (the window's character rows)
        m.mem.main[base0 + a] = rnd.randrange(256)
        m.mem.main[base1 + a] = 0
    for x in range(32):
        m.mem.main[base1 + addr(8 * x, 0)] = 0xFF
    for y in range(192):
        m.mem.main[base1 + addr(0, y)] |= 0x88   # (MODE 5 pixels 0 and 127)
        m.mem.main[base1 + addr(255, y)] |= 0x11


# ---------------------------------------------------------------------------
# Scenes

def rot(ax, ay, az):
    cx, sx, cy, sy, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    rx = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]
    ry = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    rz = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]
    mul = lambda a, b: [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return mul(rz, mul(ry, rx))


def col(r, j):
    return [r[0][j], r[1][j], r[2][j]]


SHIPS = None


def ships():
    global SHIPS
    if SHIPS is None:
        import faces
        SHIPS = dict(faces.load_ships())
    return SHIPS


HEAP = 0x0A00                                    # the slots' ship line heaps (K%)


def record_ship(m, gtype, pos, angles, slot, fire=False, explode=False):
    """LL9 for blueprint gtype (32: the dodecahedron station, type 2) in slot
    slot, at view position pos, orientation from angles (sidev, roofv, nosev
    = R x, R y, -R z: det -1, as ZINF's); firing at us (fire) or just killed
    (explode: LL9 starts its explosion cloud); the ship's data copied back to
    its slot afterwards, as the main loop does"""
    r = rot(*angles)
    side, roof, nose = col(r, 0), col(r, 1), [-c for c in col(r, 2)]
    S, F = m.S, m.F
    inwk = bytearray(37)
    for i, v in enumerate(pos):                  # x, y, z: sign-magnitude, 24-bit
        q = int(v)
        inwk[3 * i], inwk[3 * i + 1], inwk[3 * i + 2] = abs(q) & 255, (abs(q) >> 8) & 255, 0x80 if q < 0 else 0
    for k, v in enumerate((nose, roof, side)):      # INWK+9.. nosev, roofv, sidev
        for i in range(3):
            q = int(round(v[i] * 0x6000))
            mag = min(abs(q), 0x7FFF)
            inwk[9 + 6 * k + 2 * i] = mag & 255
            inwk[10 + 6 * k + 2 * i] = (mag >> 8) | (0x80 if q < 0 else 0)
    inwk[31] = 0x40 if fire else 0x80 if explode else 0
    heap = HEAP + 0x40 * slot
    inwk[33], inwk[34] = heap & 255, heap >> 8
    inwk[35] = 0x80
    for i in range(37):
        m.poke(F['INWK'] + i, inwk[i])
    t = 2 if gtype == 32 else gtype
    bp = m.mem.banks[HOME][BPSLOT - 0x8000 + 2 * (t - 1):][:2]
    m.poke(F['XX0'], bp[0])
    m.poke(F['XX0'] + 1, bp[1])
    m.poke(F['TYPE'], t)
    inf = F['K%'] + slot * S['NI%']
    m.poke(F['INF'], inf & 255)
    m.poke(F['INF'] + 1, inf >> 8)
    m.poke(F['XSAV'], slot)
    m.poke(F['FRIN'] + slot, t)
    m['QQ11'] = 0
    m.gcall(F['LL9'])
    for i in range(37):                          # (MA15's copy back to the slot)
        m.poke(inf + i, m.mem.main[F['INWK'] + i])


def sx_sy(m, vi):
    a = m.S['XX3'] + 4 * vi
    g = m.mem.main
    x = g[a] | g[a + 1] << 8
    y = g[a + 2] | g[a + 3] << 8
    return (x - 65536 if x >= 32768 else x, y - 65536 if y >= 32768 else y)


def text(m, s, x, y):
    for i, c in enumerate(s):
        m['XC'], m['YC'] = x + i + 1, y
        m.call('F_CHAR', a=ord(c), y=0x33)


def scene(m, k):
    """record scene k (0: A, 1: B, 2: C, 3: D, 4: E: the planet alone moving, for
    the incremental disc); returns what to look for"""
    S = m.S
    look = {}
    m['QQ11'] = 0
    if k == 0:                                   # the sun, top right
        m['TYPE'] = 129
        m.put16('K3', 210)
        m.put16('K4', 40)
        m['K'] = 30
        m.planet()
        look['sun'] = (210, 40)
    m['TYPE'] = 128                              # the planet
    px, py, pr = {1: (70, 130, 46), 3: (64, 136, 54), 4: (74, 126, 47)}.get(k, (60, 140, 50))
    m.put16('K3', px)
    m.put16('K4', py)
    m['K'] = pr
    m.poke(S['INWK'] + 6, 0)
    m.poke(S['INWK'] + 7, 0x40)
    m.planet()
    look['planet'] = (px - pr // 2, py + pr // 3)
    look['ships'] = []
    if k == 0:
        m.mem.blueprints('C')
        ships_rec = [(11, (-40, 10, 700), (0.4, 0.7, 0.2), dict(fire=True)),    # Cobra Mk III, firing
                     (2, (200, -40, 1400), (0.3, 0.5, 0.1), {}),               # Coriolis station
                     (13, (90, 60, 2600), (1.2, 0.3, 0.4), {}),                # Boa, far (winding)
                     (16, (-120, -60, 1000), (0.2, 0.9, 0.6), dict(explode=True))]   # Viper, exploding
    else:
        m.mem.blueprints('B')
        ships_rec = [(32, (-60, 30, 1500), (0.5, 0.2, 0.3), {}),    # Dodecahedron station
                     (20, (60, -20, 500), (0.2, 2.6, 0.5), {}),     # Adder
                     (4, (0, 50, 400), (0.7, 0.2, 0.1), {})]        # Alloy plate
    for slot, (ty, pos, ang, kw) in enumerate(ships_rec):
        record_ship(m, ty, pos, ang, slot + 2, **kw)
        if not kw.get('explode'):
            look['ships'].append((int(128 + 256 * pos[0] / pos[2]), int(96 - 256 * pos[1] / pos[2]), ty))
        else:
            look['cloud'] = (int(128 + 256 * pos[0] / pos[2]), int(96 - 256 * pos[1] / pos[2]))
            look['cslot'] = slot + 2
    look['last'] = min(ships_rec, key=lambda s: s[1][2])[:3]
    if k == 0:                                   # XX19 as the main loop leaves it: the
        m.poke(S['XX19'] + 1, HEAP >> 8)         # heap of a later ship, in another page than
                                                 # the cloud's (&0A40, slot 1's, unused): the
                                                 # frame takes the cloud's heap, both bytes,
                                                 # from its data block (finding E1, 2026-11-26)
    m['X1'], m['Y1'], m['X2'], m['Y2'] = 20, 20, 120, 90     # an enemy laser
    m.call('F_LINE')
    m['TYPE'] = 11                               # a distant ship
    m.put16('K3', 240)
    m.put16('K4', 170)
    m.call('F_SHPPT')
    for i in range(1, S['NOST'] + 1):            # the stardust (the hooks' job)
        m.poke(S['MB_SX'] + i, (37 * i + 11 * k) % 250 + 3)
        m.poke(S['MB_SY'] + i, (53 * i + 5 * k) % 186 + 3)
        m.poke(S['MB_SS'] + i, 1 + i % 3)
    m.poke(S['MB_SX'], 0)
    m.poke(S['MB_SS'], 0)
    m.call('F_CLRTEXT', a=0, y=23)
    if k == 1:
        text(m, 'LEFT VIEW', 11, 0)
        text(m, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ012345', 0, 22)
    else:
        text(m, 'FRONT VIEW', 11, 1)
        text(m, 'Hello, Model B', 9, 20)
        text(m, 'x', 31, 12)
        text(m, 'x', 0, 12)
        text(m, 'Q', 5, 5)
        text(m, 'Q', 5, 5)                       # (EOR: printed twice is gone)
        m.call('F_DELCHAR', a=10, y=20)          # the 'e' of Hello
    look['text'] = k
    m['GSIGHT'] = 1
    m['GLASV'] = 1 if k == 0 else 0
    m['LASX'], m['LASY'] = 128, 96
    return look


def frame(m, png_dir=None, name=None):
    m.vsync()
    back = m['GFRONT'] ^ 1 if m['GMODE'] & 0x80 else 0
    cyc = m.call('F_FRAME', y=0x99, watch=m.S['F_PDOT'])
    check(m['GFLIP'] == 0xFF and m['GPEND'] == back, 'the frame queued the flip to buffer %d' % back)
    if png_dir:
        png(m.buffer(back), os.path.join(png_dir, name))
    return back, cyc



# ---------------------------------------------------------------------------
# The disc layer (gfx-frame.asm's f_dprep, f_ddraw and f_disc2, the painter in
# the flight code's bank 7): a model of what it draws, and scenes

sys.path.insert(0, HERE)
import planet_caps as PCM                        # (the circle engine's model)


def fc_planet():
    """gfx-frame.asm's colour B of the planet's surface (FC_PLLE, FC_PLLO)"""
    t = open(os.path.join(REPO, '1-source-files', 'main-sources', 'gfx-frame.asm'), encoding='latin-1').read()
    m = re.search(r'FC_PLLE\s*=\s*&([0-9A-Fa-f]+)\s*:\s*FC_PLLO\s*=\s*&([0-9A-Fa-f]+)', t)
    return int(m.group(1), 16), int(m.group(2), 16)


def isqrt_hw(r):
    """the half-width table: floor(sqrt(r * r - d * d)) for d = 0 to r"""
    return [math.isqrt(r * r - d * d) for d in range(r + 1)]


def disc_spans(cx, cy, r):
    """{row: (left, right)} of a disc as f_discspans clips it (rows 1 to 191,
    columns 2 to 253; a row with nothing left of it is not there)"""
    hw, out = isqrt_hw(r), {}
    for y in range(max(cy - r, 1), min(cy + r, 191) + 1):
        n = hw[abs(y - cy)]
        xl, xr = max(cx - n, 2), min(cx + n, 253)
        if xr >= 2 and xl <= 253 and xl <= xr:
            out[y] = (xl, xr)
    return out


def le(v, n):
    return [(v >> (8 * i)) & 255 for i in range(n)]


def surface(cx, cy, r, vecs, typ, qq2):
    """the planet's circles as PF_HOOK makes them (planet_caps.py's model of
    gfx-planet7.asm and gfx-merid.asm's pc_circ): (PF_CLS, the records'
    bytes for PCB, PC_N, pc_inv, the model's base and records, and the
    unclamped thresholds' bytes for PC_TU)"""
    inwk = [0] * 36
    for k, v in enumerate(vecs[0] + vecs[1] + vecs[2]):
        q = min(abs(v), 32767)
        inwk[9 + 2 * k], inwk[10 + 2 * k] = q & 255, (q >> 8) | (0x80 if v < 0 else 0)
    base, circs = PCM.pf_records(inwk, qq2, typ)
    recs = [PCM.circ_consts(cx, cy, r, v, c8, cn, kn) for v, c8, cn, kn in circs]
    for c in recs:
        if c is not None:
            base ^= PCM.rec_parity(c)
    kept = [c for c in recs if c is not None and not c['none']]
    pcb = []
    for c in kept:
        pcb += le(c['a'], 4) + le(c['K2'], 4) + le(c['K0'], 4) + [c['s0'] & 255] + le(c['L0'], 2) + \
            le(c['C0'] >> 16, 2) + le(c['Yc'], 2) + [c['F'], c['T1'], c['T2'], c['M1'], c['M2']]
    tu = []
    for c in kept:
        tu += le(c['TU1'] & 0xFFFF, 2) + le(c['TU2'] & 0xFFFF, 2)
    cls = 0 if typ == 128 else 1
    return (cls | (0x80 if kept or base else 0)), pcb, len(kept), base, recs, tu


def surface_rows(cx, cy, r, surf):
    """the model's rows of the planet's surface: {y: (colour at the left end,
    [boundaries])}, as PC_ROWS makes them for the clipped spans"""
    spans = disc_spans(cx, cy, r)
    if not spans:
        return {}
    ndt, ndb = min(spans), max(spans)
    ndl, ndr = [255] * 192, [0] * 192
    for y, (l, rr) in spans.items():
        ndl[y], ndr[y] = l, rr
    return PCM.body_rows(surf[3], surf[4], ndt, ndb, ndl, ndr)


def put_pixel(buf, x, y, byte):
    a = addr(x, y)
    m = 0x88 >> ((x >> 1) & 3)
    buf[a] = (buf[a] & ~m & 255) | (byte & m)


def snap_row(xl, p, xs):
    """a row's colour at its left end and boundaries as f_dbat's f_snap gives
    them to the painter: each boundary on a MODE 5 pixel's left edge (x AND
    &FE), folded into the left end's colour if it lands on the span's left
    end (xl AND &FE), two landing together gone"""
    out = []
    for v in xs:
        v &= 0xFE
        if v == xl & 0xFE:
            p ^= 1
        elif out and out[-1] == v:
            out.pop()
        else:
            out.append(v)
    return p, out


def model_discs(S, discs):
    """the window (rows 1..191, columns 2..253) as the frame draws discs =
    [(kind, cx, cy, r, surf)] (surf: surface()'s, a planet's circles, or
    None) with nothing else: the bigger (the sun if not smaller) as the
    layer, with its surface (a planet's, in its colours A and B), the other
    behind it, plain; every span and boundary on whole MODE 5 pixels (the
    span's ends widened, the boundaries snapped: snap_row)"""
    buf = bytearray(SCRSZ)
    sun = [d for d in discs if d[0] == 'sun']
    pl = [d for d in discs if d[0] == 'planet']
    lay = pl[0] if pl and (not sun or sun[0][3] < pl[0][3]) else sun[0] if sun else None
    if lay is None:
        return buf
    lspans = disc_spans(*lay[1:4])
    cb = fc_planet()
    for d in discs:
        kind, cx, cy, r, surf = d
        ce, co = (S['FC_SUNE'], S['FC_SUNO']) if kind == 'sun' else (S['FC_PLANE'], S['FC_PLANO'])
        rows = surface_rows(cx, cy, r, surf) if d is lay and kind == 'planet' and surf and surf[0] & 0x80 else {}
        for y, (xl, xr) in disc_spans(cx, cy, r).items():
            p, xs = snap_row(xl, *rows.get(y, (0, [])))
            xl, xr = xl & 0xFE, xr | 1          # (whole MODE 5 pixels: f_dbat)
            for x in range(xl, xr + 1):
                if d is not lay and y in lspans and lspans[y][0] & 0xFE <= x <= lspans[y][1] | 1:
                    continue                     # (behind the layer)
                b = (p + sum(1 for v in xs if v <= x)) & 1
                c = (cb[0], cb[1]) if b else (ce, co)
                put_pixel(buf, x, y, c[y & 1])
    return buf


def rand_frame(rnd):
    """a random orientation, scaled to &6000 with a few % noise, as Elite's"""
    q = [rnd.gauss(0, 1) for _ in range(4)]
    n = math.sqrt(sum(x * x for x in q))
    w, x, y, z = [v / n for v in q]
    R = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return [[int(round(R[j][i] * 24576 * (1 + rnd.uniform(-0.04, 0.04)))) for j in range(3)] for i in range(3)]


def spin(vecs, ang):
    """the frame turned about its own y axis (as the planet spins)"""
    c, s_ = math.cos(ang), math.sin(ang)
    return [[int(round(c * v[0] - s_ * v[2])), v[1], int(round(s_ * v[0] + c * v[2]))] for v in vecs]


def disc_scene(m, discs, ships_rec=(), lines=(), hold=False):
    """record discs (as model_discs), their surface's circles in the mailbox
    as PF_HOOK leaves them (with hold, as it leaves them when it keeps the
    last ones: PF_CLS bit 6, and the mailbox's records scribbled over), then
    ships and lines over them; no stars, text or sights"""
    S = m.S
    m['QQ11'] = 0
    m['VIEW'] = 1
    fb, ff, ft = m.mem.banks[FBANK], S['f_flt'] - 0x8000, S['f_text2']
    fb[ff:ff + 3] = bytes([0x4C, ft & 255, ft >> 8])   # (no lens flare: f_flt goes straight to f_text2, as it flares in any view)
    m['PF_CLS'] = 0
    for kind, cx, cy, r, surf in discs:
        m['TYPE'] = 129 if kind == 'sun' else 128
        m.put16('K3', cx & 0xFFFF)
        m.put16('K4', cy & 0xFFFF)
        m['K'] = r
        m.poke(S['INWK'] + 6, 0)                 # (its z, far: the ships are in front)
        m.poke(S['INWK'] + 7, 0x40)
        m.planet()
        if surf and hold:
            m['PF_CLS'] = surf[0] | (0x40 if surf[0] & 0x80 else 0)
            for i in range(S['PCX_END'] - S['PCB']):
                m.poke(S['PCB'] + i, 0xA5 ^ i)
        elif surf:
            m['PF_CLS'], pcb, n, base = surf[0], surf[1], surf[2], surf[3]
            for i, v in enumerate(pcb):
                m.poke(S['PCB'] + i, v)
            m['PC_N'], m['pc_inv'] = n, base
            for i, v in enumerate(surf[5]):
                m.poke(S['PC_TU'] + i, v)
    if ships_rec:
        m.mem.blueprints('C')
    for i, (t, pos, ang) in enumerate(ships_rec):
        record_ship(m, t, pos, ang, i + 2)
    for x1, y1, x2, y2 in lines:
        m['X1'], m['Y1'], m['X2'], m['Y2'] = x1, y1, x2, y2
        m.call('F_LINE')
    for i in range(1, S['NOST'] + 1):
        m.poke(S['MB_SS'] + i, 0)
    m.call('F_CLRTEXT', a=0, y=23)
    m['GSIGHT'] = 0
    m['GLASV'] = 0


def fresh(discs, ships_rec=(), lines=(), buf=0):
    """a fresh machine's frame of the scene into buffer buf, after empty
    frames (the first frame starts buffer 0 afresh, F_INIT having marked it
    as a disc command's, which drops the planet's circles of that iteration:
    f_b0new); returns the machine and the buffer"""
    m = Machine()
    m.call('F_INIT')
    border(m)
    m.call('F_DIRECT')
    m.mem.main[m.S['FRIN'] + 1] = 0
    for _ in range(2 - buf):
        disc_scene(m, [])
        frame(m)
    disc_scene(m, discs, ships_rec, lines)
    b, _ = frame(m)
    return m, m.buffer(b)


def b6(m, name, off=0):
    return m.mem.banks[FBANK][m.S[name] + off - 0x8000]


def b7(m, name, off=0):
    """the disc layer's rows, in the flight code's bank 7 (its symbols)"""
    return m.mem.banks[COLD][m.F[name] + off - 0x8000]


def disc_tests(png_dir):
    import random
    rnd = random.Random(11)
    qq2s = ([0x4A, 0x5A, 0x48, 0x02, 0x53, 0xB7], [0x12, 0x34, 0x56, 0x78, 0x3E, 0xC5])
    print('the disc layer: single frames against the model')
    v1, v2, v3 = rand_frame(rnd), rand_frame(rnd), rand_frame(rnd)
    bb = lambda cx, cy, r, v: surface(cx, cy, r, v, 128, qq2s[0])
    cr = lambda cx, cy, r, v: surface(cx, cy, r, v, 130, qq2s[1])
    singles = [
        [('planet', 128, 96, 60, None)],
        [('sun', 40, 170, 90, None)],
        [('planet', 300, 50, 200, None)],                                  # off the right
        [('planet', -60, 100, 120, None), ('sun', 200, 30, 20, None)],     # the sun behind it
        [('sun', 128, 96, 70, None), ('planet', 60, 60, 30, None)],        # the sun the layer
        [('planet', 128, 96, 80, bb(128, 96, 80, v1))],                    # the beach ball
        [('planet', 20, 180, 150, cr(20, 180, 150, v2))],                  # craters, partly off
        [('planet', 110, 100, 90, bb(110, 100, 90, v3)), ('sun', 180, 50, 40, None)],   # and the sun
        [('planet', 128, 96, 250, bb(128, 96, 250, v2))],                  # filling the window
    ]
    for i, d in enumerate(singles):
        m, got = fresh(d)
        want = model_discs(m.S, d)
        bad = [(x, y) for y in range(1, 192) for x in range(2, 254) if pixel(got, x, y) != pixel(want, x, y)]
        check(not bad, 'disc scene %d: the window is the model%s' % (i, '' if not bad else ' (%d pixels differ, first %r)' % (len(bad), bad[0])))
        if bad:
            png(got, os.path.join(png_dir, 'disc-%d-got.png' % i))
            png(bytes(want), os.path.join(png_dir, 'disc-%d-want.png' % i))
        lay = [x for x in d if x[0] == 'planet' and x[4]]
        if lay and lay[0][4][0] & 0x80:                       # PC_ROWS' rows, as the model's
            _, cx, cy, r, surf = lay[0]
            rows = surface_rows(cx, cy, r, surf)
            rb = []
            for y, (p, xs) in rows.items():
                dy = abs(y - cy)                      # (the rows as the disc part leaves
                if dy > r:                            # them for the painter, f_lbat: each
                    continue                          # boundary on a pixel's edge, one at
                hw = math.isqrt(r * r - dy * dy)      # the span's left end, clipped to
                if cx + hw < 2 or cx - hw > 253:      # the window, folded into the
                    continue                          # colour, two together gone)
                sl = max(cx - hw, 2) & 0xFE
                c, out = p & 1, []
                for x in xs:
                    x &= 0xFE
                    if x == sl:
                        c ^= 1
                    elif out and out[-1] == x:
                        out.pop()
                    else:
                        out.append(x)
                n = b7(m, 'R_NDN', y)
                gx = [b7(m, 'R_NDX%d' % k, y) for k in range(n & 0x7F)]
                if (n >> 7, gx) != (c, out):
                    rb.append((y, (n >> 7, gx), (c, out)))
            check(not rb, 'disc scene %d: PC_ROWS\' rows are planet_caps.py\'s%s' % (i, '' if not rb else ' (row %d: %r, the model %r)' % rb[0]))
    print('the disc layer: a moving sequence (each frame against a fresh machine)')
    m = Machine()
    m.call('F_INIT')
    border(m)
    m.call('F_DIRECT')
    m.mem.main[m.S['FRIN'] + 1] = 0
    cx, cy, r = 100, 120, 50
    vecs = rand_frame(rnd)
    sx, sy, sr = 200, 40, 20
    for f in range(30):
        if f < 12 or 20 <= f < 26:               # (from 12 to 19, the disc stays put:
            cx += rnd.randint(-12, 12)           # only what the repair blacked is
            cy += rnd.randint(-10, 10)           # drawn again)
            r = max(6, min(250, r + rnd.randint(-6, 14)))
        vecs = spin(vecs, 0.25)
        kind = 'sun' if f in (6, 7) else 'planet'
        surf = None
        if kind == 'planet' and (f % 3 or f >= 20):
            surf = surface(cx, cy, r, vecs, 128 if f % 2 else 130, qq2s[f % 2])
        discs = [] if f == 10 else [(kind, cx, cy, r, surf)]
        if f in (4, 5, 13, 14, 21, 22, 23, 27):  # the second disc, moving
            sx, sy = sx - 7, sy + 5
            discs.append(('sun', sx, sy, sr + f % 3, None))
        if f in (24, 25):                        # the sun bigger: the planet behind it
            discs = [('sun', 128, 96, r + 10, None), ('planet', cx, cy, r, surf)]
        shp = [(11, (rnd.randint(-80, 80), rnd.randint(-40, 40), rnd.randint(300, 900)), (0.4 * f, 0.7, 0.2))] if f % 2 else []
        lns = [(rnd.randint(2, 253), rnd.randint(1, 191), rnd.randint(2, 253), rnd.randint(1, 191))] if f % 4 == 1 else []
        disc_scene(m, discs, shp, lns)
        b, _ = frame(m)
        got = m.buffer(b)
        _, want = fresh(discs, shp, lns, b)
        diff = [a for a in range(SCRSZ) if got[a] != want[a]]
        check(not diff, 'sequence frame %d (buffer %d): as a fresh frame%s' % (f, b, '' if not diff else ' (%d bytes differ, first at offset &%04X)' % (len(diff), diff[0])))
        if diff:
            png(got, os.path.join(png_dir, 'seq-%d-got.png' % f))
            png(want, os.path.join(png_dir, 'seq-%d-want.png' % f))

def hold_tests(png_dir):
    """the planet's records kept (gfx-frame.asm's F_PFHOLD, f_hrec): which
    iterations keep them, and each frame that keeps them, the disc moved
    since they were made (thresholds clamped to the window's rows before and
    after the move among them), byte for byte a fresh frame of the records
    made at the new centre"""
    import random
    rnd = random.Random(23)
    qq2 = [0x4A, 0x5A, 0x48, 0x02, 0x53, 0xB7]
    print('the planet\'s records kept (F_PFHOLD, f_hrec)')
    m = Machine()
    S = m.S
    m['PF_CLS'] = 0x80
    m['TYPE'], m['VIEW'] = 128, 0
    m.poke(S['INWK'] + 8, 0)
    seen = []
    steps = ((40, 50, 0, 0), (39, 50, 0, 0), (38, 50, 0, 0), (37, 51, 1, 0), (36, 51, 1, 0),   # close: every one made
             (35, 51, 2, 1),                                       # at the threshold, the last made close: kept
             (34, 51, 2, 0), (33, 51, 2, 1), (32, 51, 2, 0),        # deep space: kept with MCNT odd
             (31, 52, 2, 0), (30, 52, 2, 0), (29, 52, 3, 1),        # another radius: made
             (27, 52, 2, 0), (26, 52, 2, 0),                        # not the last iteration's: made
             (25, 52, 1, 0), (24, 52, 2, 0),                        # close again: made
             (0, 52, 2, 0), (255, 52, 2, 1), (254, 52, 2, 0))       # MCNT wraps
    for mc, r, deep, _ in steps:
        m['MCNT'] = mc
        m.poke(S['INWK'] + 8, deep)
        m['PF_CLS'] = 0x80
        m.call('F_PFHOLD', a=r)
        seen.append((mc, bool(m.mpu.p & 1), m['PF_CLS'] >> 6))
    want = [(mc, bool(k), 3 if k else 2) for mc, _, _, k in steps]
    check(seen == want, 'F_PFHOLD: made every iteration of a close planet, kept in deep space with MCNT odd, the radius the same, the call the last iteration\'s%s' % (
        '' if seen == want else ' (%r)' % seen))
    if 'pm_isqrt' not in m.F:                   # (f_dprep runs f_hrec only with _CIRCLES)
        print('kept records: no circle engine in this build')
        return
    m = Machine()
    m.call('F_INIT')
    border(m)
    m.call('F_DIRECT')
    m.mem.main[m.S['FRIN'] + 1] = 0
    disc_scene(m, [])                            # (the first frame drops the circles:
    frame(m)                                     # fresh's f_b0new)
    vecs = rand_frame(rnd)
    for f, (cx, cy, r, typ, made) in enumerate(((110, 90, 70, 128, True), (118, 84, 70, 128, False),
                                               (118, 84, 70, 128, True), (90, 120, 70, 128, False),
                                               (100, 60, 120, 130, True), (96, 20, 120, 130, False),
                                               (100, 60, 120, 130, True), (140, 170, 120, 130, False),
                                               (60, 100, 90, 128, True), (61, 101, 90, 128, False))):
        if made:
            vecs = spin(vecs, 0.3)
        surf = surface(cx, cy, r, vecs, typ, qq2)
        disc_scene(m, [('planet', cx, cy, r, surf)], hold=not made)
        b, _ = frame(m)
        got = m.buffer(b)
        _, want = fresh([('planet', cx, cy, r, surf)], buf=b)
        diff = [a for a in range(SCRSZ) if got[a] != want[a]]
        check(not diff, 'kept records, frame %d (%s): as a fresh frame of them made there%s' % (
            f, 'made' if made else 'kept', '' if not diff else ' (%d bytes differ, first at offset &%04X)' % (len(diff), diff[0])))
        if diff:
            png(got, os.path.join(png_dir, 'hold-%d-got.png' % f))
            png(want, os.path.join(png_dir, 'hold-%d-want.png' % f))


def dchar_tests():
    """F_DCHAR (FG_DCHAR, the game's direct-mode text): each character's glyph
    (font4.py's) in yellow in its cell of buffer 1, EORed with C clear (twice:
    gone) and ORed with C set, nothing else written"""
    import font4, random
    print('the direct-mode text (F_DCHAR)')
    m = Machine()
    m.call('F_INIT')
    base, rnd = m.S['SCREEN%'], random.Random(3)
    bad = []
    for i in range(200):
        ch, col, row = rnd.randrange(32, 128), rnd.randrange(32), rnd.randrange(24)
        before = bytes(rnd.randrange(256) for _ in range(SCRSZ))
        m.mem.main[base:base + SCRSZ] = before
        m['XC'] = col + 1
        orr = i & 1
        m.call('F_DCHAR', a=ch, y=row, c=orr)
        got, want = m.buffer(1), bytearray(before)
        for k, r in enumerate(font4.rows(chr(ch))):
            a = addr(8 * col, 8 * row + k)
            want[a] = (want[a] | r * 0x11) if orr else (want[a] ^ r * 0x11)
        if got != bytes(want):
            bad.append((ch, col, row, orr))
        if not orr:
            m.call('F_DCHAR', a=ch, y=row)
            if m.buffer(1) != before:
                bad.append((ch, col, row, 'twice'))
    check(not bad, 'F_DCHAR: glyphs EORed and ORed into their cells of buffer 1%s' % ('' if not bad else ' (wrong for %r)' % bad[:3]))


def flare_tests():
    """the lens flare's probe test (gfx-flare.asm's fl_inpl, in bank 5): the
    probe (fl_vx, row Y) is inside the planet's disc when dx^2 + dy^2 <= r^2,
    the frame layer's half-width test (|dx| <= floor(sqrt(r^2 - dy^2)), F_HW)
    exactly, for random probes and discs"""
    import random
    print('the lens flare\'s probes')
    m = Machine()
    b5 = syms_of('bank5')
    mem = m.mem
    rnd = random.Random(5)
    bad, cy = [], []
    for i in range(3000):
        px, py, r = rnd.randrange(-300, 560), rnd.randrange(-300, 500), rnd.randrange(256)
        x, y = rnd.randrange(2, 254), rnd.randrange(1, 192)
        for k, v in enumerate((px & 0xFFFF, py & 0xFFFF)):
            m.put16('FLM_PLX', v, 2 * k)
        m['FLM_PLR'] = r
        mem.banks[RBANK][b5['r_zb'] - 6 + 0x18 - 0x8000] = x   # (fl_vx: RZB + &18, bank 5's)
        mem.sel = RBANK
        mem.main[STUB:STUB + 5] = bytes([0xA0, y, 0x20, b5['fl_inpl'] & 255, b5['fl_inpl'] >> 8])
        cy.append(m.gcall_at(STUB, 5))
        dx, dy = abs(x - px), abs(y - py)
        want = dy <= r and dx < 256 and dx <= math.isqrt(r * r - dy * dy)
        if bool(m.mpu.p & 1) != want or m.mpu.y != y:
            bad.append((x, y, px, py, r))
    mem.sel = HOME
    check(not bad, 'fl_inpl: inside the planet\'s disc as its half-widths have it (%.0f cycles)%s' % (
        sum(cy) / len(cy), ' (wrong for %r)' % bad[:3] if bad else ''))


def pmath_tests(quick=False):
    """the circle engine's arithmetic in the flight code's bank 4 (a build
    with _CIRCLES: gfx-merid.asm's first part) against exact models:
    pm_isqrt for every 16-bit n (the root and the remainder), pm_fdiv against
    planet_caps.fdiv, pm_mul16 (and pm_sq16, once the engine has it) against
    the product, for random operands of every bit length (0 to 32 bits; 0 to
    16 for the products)"""
    import random
    m = Machine()
    F, mem = m.F, m.mem
    if 'pm_isqrt' not in F:
        print('pmath: no circle engine in this build')
        return
    print('the circle engine\'s arithmetic')
    mem.sel = HOME
    bk = mem.banks[HOME]
    zp = mem.main

    def put(a, v):
        if 0x8000 <= a < 0xC000:
            bk[a - 0x8000] = v
        else:
            zp[a] = v

    def get(a):                                  # (the engine's variables: zero page,
        return bk[a - 0x8000] if 0x8000 <= a < 0xC000 else zp[a]   # or bank 4)
    TT, PP, PA, PB = (F.get(k, d) for k, d in (('pm_tt', 0x20), ('pm_p', 0x18), ('pm_a', 0x10), ('pm_b', 0x14)))
    rnd = random.Random(7)
    rb = lambda n: rnd.getrandbits(n) if n else 0
    cy, bad = [], []
    for n in range(0, 65536, 7 if quick else 1):
        mem.main[STUB:STUB + 7] = bytes([0xA2, n & 255, 0xA9, n >> 8, 0x20, F['pm_isqrt'] & 255, F['pm_isqrt'] >> 8])
        cy.append(m.gcall_at(STUB, 7))           # (n in A and X)
        f = math.isqrt(n)
        if m.mpu.a != f or get(TT) | get(TT + 1) << 8 != n - f * f:
            bad.append(n)
    check(not bad, 'pm_isqrt: every n (%.0f cycles)%s' % (sum(cy) / len(cy), ' (wrong for %r)' % bad[:6] if bad else ''))
    if 'pcv' in F:                               # pf_tilt
        cy, bad = [], []
        for i in range(600):
            for o in range(9, 27):                  # (vectors as Elite's: sign-magnitude,
                zp[F['INWK'] + o] = rnd.getrandbits(8)  # no negative zero)
            for o in range(9, 27, 2):
                if zp[F['INWK'] + o] | (zp[F['INWK'] + o + 1] & 0x7F) == 0:
                    zp[F['INWK'] + o + 1] = 0
            x = rnd.choice((9, 15, 21))
            y = 0 if i % 3 == 0 else rnd.choice([v for v in (9, 15, 21) if v != x])
            f = 0 if not y else rnd.getrandbits(3)
            mem.main[STUB:STUB + 9] = bytes([0xA9, f, 0xA2, x, 0xA0, y, 0x20, F['pf_tilt'] & 255, F['pf_tilt'] >> 8])
            cy.append(m.gcall_at(STUB, 9))
            inwk = [zp[F['INWK'] + k] for k in range(36)]
            want = PCM.pf_tilt(inwk, x, y, f)
            got = [(get(F['pcv'] + 2 * j), get(F['pcv'] + 2 * j + 1)) for j in range(3)]
            kn = get(F['pcn']) | get(F['pcn'] + 1) << 8
            if got != want or kn != PCM.pf_kn(y, f):
                bad.append((x, y, f, got, want))
        check(not bad, 'pf_tilt against planet_caps.pf_tilt (%.0f cycles)%s' % (sum(cy) / len(cy), ' (wrong for %r)' % bad[:2] if bad else ''))
    P = F['pm_P']
    cy, bad = [], []
    for i in range(1200):
        u, v = rb(rnd.randrange(33)), rb(rnd.randrange(33))
        if v == 0:
            v = 1 + rb(rnd.randrange(32))
        for k in range(4):
            put(P + k, (u >> 8 * k) & 255)
            put(P + 4 + k, (v >> 8 * k) & 255)
        m.mpu.x, m.mpu.y = 0, 4
        mem.main[STUB:STUB + 7] = bytes([0xA2, 0, 0xA0, 4, 0x20, F['pm_fdiv'] & 255, F['pm_fdiv'] >> 8])
        c = m.gcall_at(STUB, 7)
        cy.append(c)
        got = sum(get(PP + k) << 8 * k for k in range(4))
        if got != PCM.fdiv(u, v):
            bad.append((u, v, got))
    check(not bad, 'pm_fdiv against planet_caps.fdiv (%.0f cycles)%s' % (sum(cy) / len(cy), ' (wrong for %r)' % bad[:4] if bad else ''))
    for name, two in (('pm_mul16', True), ('pm_sq16', False)):
        if name not in F:
            continue
        cy, bad = [], []
        for i in range(3000):
            u, v = rb(rnd.randrange(17)), rb(rnd.randrange(17))
            if not two:
                v = u
            for a, b in ((PA, u & 255), (PA + 1, u >> 8), (PB, v & 255), (PB + 1, v >> 8)):
                put(a, b)
            cy.append(m.gcall(F[name]))
            got = sum(get(PP + k) << 8 * k for k in range(4))
            if got != u * v:
                bad.append((u, v, got))
        check(not bad, '%s against the product (%.0f cycles)%s' % (name, sum(cy) / len(cy), ' (wrong for %r)' % bad[:4] if bad else ''))


def main():
    global STUB
    from test_routines import map_constants
    STUB = syms_of('flight')['PROGM_USED%']       # (main RAM no build uses)
    if STUB + 9 > map_constants()['PROGM_END%']:
        STUB = 0x0DA0                             # (or, when the hot pass leaves less than
                                                  # the caller's 9 bytes there, page &0D
                                                  # after CATD: DFS's NMI workspace on the
                                                  # machine, and nothing's on py65)
    args = sys.argv[1:]
    png_dir = OUT
    if '--png' in args:
        png_dir = args[args.index('--png') + 1]
    if '--nobuild' not in args:
        build()
    global ROMSEL
    ROMSEL = consts().get('ROMSEL', 0xFE30)
    m = Machine()
    S = m.S
    print('F_INIT, F_DIRECT')
    m.call('F_INIT')
    border(m)
    b1_before = m.buffer(1)
    m.call('F_DIRECT')
    check(m['GMODE'] == 0 and m['GFRONT'] == 1, 'F_DIRECT: direct mode, buffer 1 on show')
    m['QQ11'] = 1                                # text drawn directly: noted (the
    text(m, '15', 1, 1)                          # first three), then given to the
    text(m, 'DIRECT', 4, 3)                      # cells buffer 0 may show
    m.call('F_DIRECT')
    m.mem.main[S['FRIN'] + 1] = 129              # the sun in slot 1, up and to the right
    for i, v in enumerate((0, 0x40, 0, 0, 0x30, 0, 0, 0x60, 0)):
        m.poke(S['K%'] + S['NI%'] + i, v)

    print('frame 1: scene A on buffer 0')
    look = scene(m, 0)
    b, cyc1 = frame(m, png_dir, 'frame-1.png')
    buf0, buf1 = m.buffer(0), m.buffer(1)
    check(b == 0 and m['GMODE'] & 0x80, 'the first frame entered space mode and drew buffer 0')
    border_ok = all(buf0[addr(8 * x, 0)] == b1_before[addr(8 * x, 0)] for x in range(32)) and \
        all(buf0[addr(0, y)] & 0x88 == b1_before[addr(0, y)] & 0x88 and
            buf0[addr(255, y)] & 0x11 == b1_before[addr(255, y)] & 0x11 for y in range(192))
    check(border_ok, "buffer 1's border copied to buffer 0")
    check(buf1 == b1_before, "buffer 1 (TTX66's) left as it was")
    g = m.mem.main                               # the cloud's particles: the vertices
    inf = m.F['K%'] + look['cslot'] * S['NI%']   # (4n + 6 in its heap's byte #2) times
    hp = g[inf + 33] | g[inf + 34] << 8          # the particles per vertex (PTCLS's U + 1),
    cnt = g[hp + 1] ^ (0xFF if g[hp + 1] & 0x80 else 0)   # less those off the screen
    want = (g[hp + 2] - 6) // 4 * ((cnt >> 3 | 1) + 1)
    check(m.watched >= want // 2, "the explosion cloud drawn from its own heap (%d particles of %d)" % (m.watched, want))
    cx, cy = look['cloud']
    check(sum(pixel(buf0, x, y) == 3 for x in range(max(cx - 24, 2), min(cx + 24, 253))
              for y in range(max(cy - 24, 1), min(cy + 24, 191))) >= 8, "the explosion's particles drawn")
    ty, pos, ang = look['last']                  # the nearest ship, projected last
    s = ships()[ty]
    r = rot(*ang)
    side, roof, nose = col(r, 0), col(r, 1), [-c for c in col(r, 2)]
    near = 0
    for vi, v in enumerate(s['verts']):
        p3 = [pos[i] + v['x'] * side[i] + v['y'] * roof[i] + v['z'] * nose[i] for i in range(3)]
        ex, ey = 128 + 256 * p3[0] / p3[2], 96 - 256 * p3[1] / p3[2]
        gx, gy = sx_sy(m, vi)
        near += abs(gx - ex) <= 4 and abs(gy - ey) <= 4
    check(near >= len(s['verts']) // 3, 'the frame projected the nearest ship (%d of %d vertices where they should be)' % (near, len(s['verts'])))
    check(all(pixel(buf0, x, y) == 0 for y in range(1, 192) for x in (0, 1, 254, 255)
              if pixel(b1_before, x, y) == 0), 'nothing drawn on the border')
    sx, sy = look['sun']
    check(buf0[addr(sx, sy)] == S['FC_SUNE'] if (sy & 1) == 0 else buf0[addr(sx, sy)] == S['FC_SUNO'],
          "the sun's colour at its centre")
    lit = lambda x, y: any(pixel(buf0, x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1))
    for x, y, t in look['ships']:
        check(lit(x, y), 'ship type %d drawn at (%d, %d)' % (t, x, y))
    check(any(pixel(buf0, x, y) == 3 for x in range(88, 128) for y in range(8, 16)), "the title's glyphs drawn")
    check(all(pixel(buf0, x, y) == 0 for x in range(40, 48) for y in range(40, 48)), "the 'Q' printed twice is gone")
    check(pixel(buf0, 128 - 15, 96) != 0 and pixel(buf0, 128, 96 + 15) != 0, 'the sights drawn')
    ref_text = buf0

    print('frame 2: scene B on buffer 1 (the light from the sun)')
    m.mem.main[S['FRIN'] + 1] = 0                # (the fixed light from here on)
    scene(m, 1)
    b, cyc2 = frame(m, png_dir, 'frame-2.png')
    check(b == 1, 'the second frame drew buffer 1')
    check(m.buffer(0) == buf0, 'buffer 0 untouched by it')

    print('frame 3: scene C on buffer 0, over scene A')
    scene(m, 2)
    b, cyc3 = frame(m, png_dir, 'frame-3.png')
    got = m.buffer(0)

    print('a fresh machine: scene C alone on buffer 0')
    m2 = Machine()
    m2.call('F_INIT')
    border(m2)
    m2.call('F_DIRECT')
    m2.mem.main[S['FRIN'] + 1] = 0
    scene(m2, 2)
    frame(m2)
    want = m2.buffer(0)
    diff = [a for a in range(SCRSZ) if got[a] != want[a]]
    check(not diff, 'the repair: buffer 0 after scene A then C is buffer 0 after C alone%s' % (
        '' if not diff else ' (%d bytes differ, first at offset &%04X)' % (len(diff), diff[0])))
    if diff:
        bad = bytearray(want)
        for a in diff:
            bad[a] = 0xF0
        png(bytes(bad), os.path.join(png_dir, 'frame-3-diff.png'))

    print('frames 4 and 5: scenes D and E (the planet moving, alone) on buffers 1 and 0')
    scene(m, 3)
    frame(m, png_dir, 'frame-4.png')
    scene(m, 4)
    b, cyc5 = frame(m, png_dir, 'frame-5.png')
    got = m.buffer(0)
    m3 = Machine()
    m3.call('F_INIT')
    border(m3)
    m3.call('F_DIRECT')
    m3.mem.main[S['FRIN'] + 1] = 0
    scene(m3, 4)
    frame(m3)
    want = m3.buffer(0)
    diff = [a for a in range(SCRSZ) if got[a] != want[a]]
    check(b == 0 and not diff, 'the incremental disc: buffer 0 after scenes A, C and E is buffer 0 after E alone%s' % (
        '' if not diff else ' (%d bytes differ, first at offset &%04X)' % (len(diff), diff[0])))
    if diff:
        bad = bytearray(want)
        for a in diff:
            bad[a] = 0xF0
        png(bytes(bad), os.path.join(png_dir, 'frame-5-diff.png'))

    disc_tests(png_dir)
    hold_tests(png_dir)
    dchar_tests()
    flare_tests()
    pmath_tests('--quick' in args)

    fr = m.mains['F_FRAME']
    print('cycles (py65\'s): F_FRAME %s (frame 1 includes clearing buffer 0); F_CHAR %d' % (
        ', '.join(str(c) for c in (cyc1, cyc2, cyc3, cyc5)), max(m.cycles['F_CHAR'])))
    print('main RAM accesses: F_FRAME %s; Electron estimate (cycles + 1.5 x main RAM accesses: two or '
          'three 2 MHz cycles each, against one): %s' % (
              ', '.join(str(fr[i]) for i in (0, 1, 2, 4)),
              ', '.join('%.0f' % (c + 1.5 * fr[i]) for c, i in ((cyc1, 0), (cyc2, 1), (cyc3, 2), (cyc5, 4)))))
    print('PNGs in %s: frame-1.png, frame-2.png, frame-3.png' % png_dir)
    if FAILS:
        print('%d check(s) failed' % len(FAILS))
        sys.exit(1)
    print('all checks passed')


if __name__ == '__main__':
    main()
