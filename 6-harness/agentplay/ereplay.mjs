#!/usr/bin/env node
// Replay an agentplay input log (inputs.jsonl, recorded by agentplay.mjs on the Model B)
// into the reference (the released disc, on jsbeeb: lib.mjs's BMachine, as agentplay runs
// it) and an Electron candidate (elib.mjs, on clkh), read for read, and compare the game
// state at every MLOOP.
//
// node 6-harness/agentplay/ereplay.mjs --log inputs.jsonl [--cand build.json] [--ref build.json]
//      [--until N] [--deadregs] [--keepgoing N] [--refpatch FILE|none] [--strict] [--out DIR]
//      [--control P]
// (ELKSCREEN=1: OUT/screens.txt, the candidate's screen buffers' hash at each MLOOP)
//
// Both machines number their input reads ("polls") as lib.mjs does (k at DOKEY, w for RDKEY
// waits, the pause loop FREEZE's included, d for DKS4's CTRL in hyperspace, c for OSRDCH from
// OSWORD 0) and answer each from the log by poll number: the keys of a k or w record (none if
// the poll has no record), CTRL down for a d record, a c record's character. The kind and
// routine of the candidate's poll N must be the reference's poll N's (control flow). As
// session.mjs: RAND seeded at TT170 from the header's seed (seedBytes), the header's
// commander patched at the first QU5 (styles.mjs COMMANDERS), the log's chaos pokes written
// at their iterations' MLOOP in both machines, the reference's patches (build.json's
// "patches", and the fourth, sunref.json beside the candidate's build.json, or --refpatch),
// the candidate's boot leftovers seeded from the reference at TT170, the filing system's
// bytes zeroed at MLOOP, M% and DIALS and left out of the comparison, the gate's --loose
// exclusions (--strict for none).
//
// The reference also checks that it reproduces the log: every logged read must come at the
// same poll number with the same kind, routine and iteration as recorded.
//
// Reported: the first divergence (iteration, read, fields), control-flow differences, BRKs
// (the reference's, every BRK; the candidate's, each entry of the game's BRK handlers BRBR
// and MEBRK, with the error), hangs (no read and no iteration for HANG_SECS, 30, emulated
// seconds), the PC in page 0 or 1. Runs to the log's end record (or --until N: iterations
// 0 to N). --control P is a negative control: the candidate alone gets no keys at read P
// (a k or w read with keys in the log), so the replay must then report a divergence or a
// control-flow difference. Exit status 0 clean, 1 findings, 2 error. --out DIR writes summary.json there.
import { BMachine, compareSetup, diffSnaps, fieldName, groupOf, CYCLES_PER_FRAME, ROOT } from "./lib.mjs";
import { seedBytes } from "./session.mjs";
import { COMMANDERS } from "./styles.mjs";
import { loadBuild, loadRefPatch, progHooks } from "../blib.mjs";
import { runElite, isElectron } from "../elib.mjs";
import { parseArgs } from "../args.mjs";
import { readFileSync, writeFileSync, mkdirSync } from "fs";
import { gzipSync } from "zlib";
import { resolve } from "path";

const a = parseArgs({ log: "value", cand: "value", ref: "value", until: "value", deadregs: "flag", keepgoing: "value", refpatch: "value", strict: "flag", out: "value", control: "value" });
const CONTROL = a.control !== undefined ? +a.control : -1;
if (!a.log) { console.error("--log inputs.jsonl"); process.exit(2); }
const HANG_SECS = +(process.env.HANG_SECS || 30);
const REF = resolve(a.ref || `${ROOT}4-reference-binaries/sth/build.json`);
const CAND = resolve(a.cand || `${ROOT}3-assembled-output/build.json`);
const KEEPGOING = +(a.keepgoing || 0);

// ---- the log
const lines = readFileSync(a.log, "utf8").split("\n").filter(Boolean).map(l => JSON.parse(l));
const H = lines.find(l => l.header);
if (!H) { console.error("no header in", a.log); process.exit(2); }
const rlog = new Map(), pokes = new Map();
let logEnd = null;
for (const e of lines) {
    if (e.p !== undefined) rlog.set(e.p, e);
    else if (e.poke !== undefined) pokes.set(e.poke, e.v);
    else if (e.end) logEnd = e;
}
if (H.workarounds && H.workarounds.length) console.log(`note: the log's session used workarounds ${H.workarounds.join(",")} (not applied here)`);
if (H.refdisc || H.canddisc) { console.error("a log that starts from a saved disc (--refdisc/--canddisc, mode load) is not supported"); process.exit(2); }
const lastIter = a.until !== undefined ? +a.until : logEnd ? logEnd.iter - 1 : Infinity;
if (!isFinite(lastIter)) { console.error("the log has no end record: pass --until N"); process.exit(2); }

// the answer to poll p of a kind, from the log (session.mjs's keysFor, dksFor, charFor)
const findings = [];
let stop = false;
const finding = (kind, text, extra = {}) => { findings.push({ kind, text, ...extra }); console.log(`FINDING ${kind}: ${text}`); };
const answer = (p, kind) => {
    const e = rlog.get(p);
    if (kind === "d") return !!(e && e.t === "d");
    if (kind === "c") {
        if (!e || e.ch === undefined) { finding("internal", `no character logged for read ${p}`); stop = true; return 13; }
        return e.ch;
    }
    return e && e.k ? e.k : [];
};

// ---- the reference
const rb = loadBuild(REF), cb = loadBuild(CAND);
if (!isElectron(cb)) { console.error(`${CAND} is not an Electron build (build.json "machine")`); process.exit(2); }
{
    const csy = { ...cb.loader, ...cb.progs.docked.sy, ...cb.progs.flight.sy };
    const miss = [...new Set([...pokes.values()].flat().map(([sym]) => sym))].filter(sym => csy[sym] === undefined);
    if (miss.length) { console.error(`the log pokes ${miss.join(" ")}, which the candidate's symbols do not define`); process.exit(2); }
}
const refPatch = a.refpatch === "none" ? null : a.refpatch ? JSON.parse(readFileSync(a.refpatch, "utf8"))
    : rb.progs.flight.sy.SUNPK === undefined ? loadRefPatch(CAND) : null;
const rand = H.seed !== undefined ? seedBytes(H.seed) : null;
const cmdr = COMMANDERS[H.commander || "jameson"];
if (!cmdr) { console.error(`unknown commander ${H.commander}`); process.exit(2); }
const refPolls = new Map();         // poll -> { t, s, key, i }, until the candidate has made it
const logCheck = { ok: 0, bad: 0, first: [] };
const ref = new BMachine({
    name: "ref", build: rb, rand, patch: cmdr.patch ? m => cmdr.patch(m) : null, refPatch,
    input: {
        poll(ctx) {
            refPolls.set(ctx.poll, { t: ctx.kind, s: ctx.site, key: ctx.key, i: ctx.iter });
            const e = rlog.get(ctx.poll);
            if (e) {
                if (e.t === ctx.kind && e.s === ctx.site && e.i === ctx.iter) logCheck.ok++;
                else { logCheck.bad++; if (logCheck.first.length < 5) logCheck.first.push(`read ${ctx.poll}: logged ${e.t} ${e.s} iteration ${e.i}, replayed ${ctx.kind} ${ctx.site} iteration ${ctx.iter}`); }
            }
            return answer(ctx.poll, ctx.kind);
        },
    },
});
ref.pokes = pokes;
await ref.boot();
let refDead = false;
// run the reference until cond() holds (false: it hung, crashed or stopped)
function refUntil(cond) {
    while (!cond()) {
        if (refDead) return false;
        ref.run(CYCLES_PER_FRAME);
        if (ref.error) { finding("ref-error", `reference: ${ref.error}`); refDead = true; }
        if (ref.started && ref.cpu.pc < 0x200) { finding("crash", `ref: PC &${ref.cpu.pc.toString(16)} at iteration ${ref.iter}`); refDead = true; }
        if (ref.started && ref.cyclesNow() - ref.lastProgressCycles > HANG_SECS * 2e6) {
            finding("ref-hang", `ref: no read and no iteration for ${HANG_SECS} emulated seconds (PC &${ref.cpu.pc.toString(16)}, ${ref.prog} ${ref.labelOf(ref.cpu.pc) || "?"}, iteration ${ref.iter}, read ${ref.polls})`);
            refDead = true;
        }
        if (!ref.started && ref.emuSecs() > 300) { finding("no-start", "ref: no TT170 in 300 emulated seconds"); refDead = true; }
    }
    return true;
}
if (!refUntil(() => ref.started)) process.exit(2);

// ---- the candidate
const cs = compareSetup(rb, ref.regions, !a.strict);
const t0 = Date.now();
let cp = 0, lastProgress = 0, compared = 0, div = null, after = null, cfDiv = null;
const check = (kind, site, key) => {
    const p = cp++;
    if (!refUntil(() => ref.polls > p)) { stop = true; return p; }
    const r = refPolls.get(p);
    refPolls.delete(p);
    if (!cfDiv && (r.t !== kind || r.s !== site || (kind === "d" && r.key !== key))) {
        cfDiv = { poll: p, ref: r, cand: { t: kind, s: site } };
        finding("control-flow", `read ${p}: reference ${r.t} from ${r.s} (iteration ${r.i}), candidate ${kind} from ${site} (iteration ${ciIter})`, { poll: p });
        stop = true;
    }
    return p;
};
let ciIter = 0, cEmu = 0;
const pilot = {
    freeze: true,
    keys(ctx) {
        ciIter = ctx.iterOf();
        const k = ctx.kind === "dokey" ? "k" : "w";
        const p = check(k, k === "k" ? "DOKEY" : ctx.site + (ctx.waitFor ? "<" + ctx.waitFor : ""));
        lastProgress = cEmu;
        if (p === CONTROL) { console.log(`control: the candidate's read ${p} answered with no keys (the log's ${JSON.stringify(answer(p, k))})`); return []; }
        return answer(p, k);
    },
    dks(ctx) { ciIter = ctx.iterOf(); const p = check("d", ctx.site, ctx.key); lastProgress = cEmu; return answer(p, "d"); },
    rdch(ctx) { ciIter = ctx.iterOf(); const p = check("c", "OSRDCH"); lastProgress = cEmu; return answer(p, "c"); },
};
// the candidate's BRKs: each entry of the game's BRK handlers (BRBR, MEBRK), with the error
const candBrks = [];
const ph = progHooks(cb, {});
const brkHooks = [];
for (const p of ["flight", "docked"]) for (const n of ["BRBR", "MEBRK"]) {
    let h = null; try { h = ph.hookOf(p, n); } catch { }
    if (h && !brkHooks.some(x => x.a === h.a && x.map === h.map && x.sig.join() === h.sig.join())) brkHooks.push({ ...h, prog: null, fn: ({ e, iter }) => {
        const ptr = e.rb(0xfd) | e.rb(0xfe) << 8;
        let msg = ""; for (let i = 1; i < 40; i++) { const c = e.rb((ptr + i) & 0xffff); if (!c) break; msg += c >= 32 && c < 127 ? String.fromCharCode(c) : "."; }
        candBrks.push({ iter, poll: cp, handler: n, code: e.rb(ptr), msg });
        return false;
    } });
}
let seededN = 0;
const cand = await runElite({
    build: cb, pilot, iters: lastIter + 1, maxSecs: 1e9, deadRegs: !!a.deadregs,
    patch: cmdr.patch ? m => cmdr.patch({ ...m, sy: { ...cb.loader, ...m.sy } }) : null, patchAt: "QU5",   // (NA% is the loader's)
    rand, pokes, settleAtDials: true, hooks: brkHooks, screen: !!process.env.ELKSCREEN,
    seedBoot: (cregions, written, crb) => {
        const out = []; let o = 0;
        for (const [, n, name] of ref.regions) {
            const c = cregions.find(r => r[2] === name);
            if (c && c[1] === n) for (let i = 0; i < n; i++) if (!written.has(c[0] + i) && crb(c[0] + i) !== ref.init[o + i]) out.push([c[0] + i, [ref.init[o + i]]]);
            o += n;
        }
        seededN = out.length;
        return out;
    },
    onIter: (i, s, res) => {
        lastProgress = cEmu;
        const b = res.snaps.pop(), fb = res.fsDirty.pop();
        res.snaps.length = 0; res.fsDirty.length = 0;
        if (compared === 0) {
            for (let k = 0; k < ref.regions.length; k++) {
                const [, n, nm] = ref.regions[k], c = res.regions[k];
                if (!c || c[1] !== n || c[2] !== nm) { finding("internal", `region ${nm} differs in size: ref ${n}, cand ${c && c[1]}`); stop = true; return; }
            }
        }
        if (!refUntil(() => ref.snaps.length && ref.snaps[0][0] >= i)) { stop = true; return; }
        while (ref.snaps.length && ref.snaps[0][0] < i) ref.snaps.shift();
        const [ri, ra, fa] = ref.snaps.shift();
        if (ri !== i) { finding("internal", `iteration mismatch: ref ${ri}, cand ${i}`); stop = true; return; }
        compared = i + 1;
        const d = diffSnaps(cs, ra, b, fa, fb);
        if (d.length && !div) {
            const fields = d.slice(0, 200).map(o => ({ addr: cs.offAddr[o], field: fieldName(cs, cs.offAddr[o]), group: groupOf(cs, cs.offAddr[o]), ref: ra[o], cand: b[o] }));
            const groups = {};
            for (const f of fields) (groups[f.group] ||= []).push(f.field);
            div = { iter: i, poll: ref.iterInfo[i]?.[0], candPoll: cp, fields };
            finding("divergence", `game state differs at iteration ${i} (read ${div.poll}): ${Object.entries(groups).map(([g, fs]) => `${g}: ${[...new Set(fs)].slice(0, 8).join(", ")}${fs.length > 8 ? " ..." : ""}`).join("; ")}`, { iter: i });
            for (const f of fields.slice(0, 24)) console.log(`  ${f.field} (&${f.addr.toString(16)}): ref &${f.ref.toString(16)} cand &${f.cand.toString(16)}`);
        } else if (d.length) {
            after ||= { iters: 0, fields: {} };
            after.iters++;
            for (const o of d.slice(0, 50)) { const f = fieldName(cs, cs.offAddr[o]); after.fields[f] = (after.fields[f] || 0) + 1; }
        }
        if (div && i >= div.iter + KEEPGOING) stop = true;
        if (i % 500 === 0 && i) console.log(`  iteration ${i}, read ${cp}, ${((Date.now() - t0) / 1000).toFixed(0)} s wall, ${(ref.emuSecs() / 60).toFixed(2)} game minutes`);
    },
    tick: ({ iter, emuSecs, pc, e }) => {
        cEmu = emuSecs;
        if (stop) return true;
        if (iter > 0 && pc < 0x200) { finding("crash", `cand: PC &${pc.toString(16)} at iteration ${iter}`); return true; }
        if (emuSecs - lastProgress > HANG_SECS && lastProgress > 0) {
            // (the reference at the same read, stalled too: the original's own hang)
            const refStalled = !refUntil(() => ref.polls > cp) && findings.at(-1)?.kind === "ref-hang";
            // (HANGHIST=FILE: clkh's last 4096 opcode fetches, PC and slot, for the hang's loop)
            if (process.env.HANGHIST && e) {
                const zp = e.ask("m -1 0 256"), ptr = zp[0x67] | zp[0x68] << 8, blk = e.ask(`m -1 ${ptr} 64`);
                const hx = b => Array.from(b).map(x => x.toString(16).padStart(2, "0")).join(" ");
                writeFileSync(process.env.HANGHIST, e.ask("hist").toString() + `\nZP ${hx(zp)}\nAT &${ptr.toString(16)}: ${hx(blk)}\n`);
            }
            finding(refStalled ? "hang-both" : "hang", `cand: no read and no iteration for ${HANG_SECS} emulated seconds (PC &${pc.toString(16)}, iteration ${iter}, read ${cp})`);
            return true;
        }
        return false;
    },
});
const wall = (Date.now() - t0) / 1000;
if (cand.error === "OSRDCH") finding("unsupported", `OSRDCH at read ${cp}: not answered`);
else if (cand.error) finding("cand-error", cand.error);
// BRKs: the reference's (every BRK once the game started) and the candidate's (its handlers)
const refBrks = ref.brks.map(b => ({ iter: b.iter, poll: b.polls, msg: b.msg, fromRom: b.fromRom }));
for (const b of ref.brks.filter(b => !b.fromRom)) finding("ref-brk", `ref: BRK in game code at iteration ${b.iter}: ${b.msg}`);
const rm = refBrks.filter(b => b.iter < compared).map(b => b.msg), cm = candBrks.filter(b => b.iter < compared).map(b => b.msg);
if (rm.join("|") !== cm.join("|")) finding("brk-mismatch", `BRKs differ: ref [${rm.join("; ")}], cand [${cm.join("; ")}]`);
// the log's own reads reached, and how many reads the reference made by the last compared iteration
const logged = [...rlog.keys()].filter(p => p < ref.polls).length;
if (logCheck.bad) finding("log-mismatch", `the reference made ${logCheck.bad} logged reads differently: ${logCheck.first.join("; ")}`);
const gameMin = (ref.iterInfo[compared - 1]?.[1] || 0) / 60;
const bad = findings.filter(f => f.kind !== "hang-both");
const summary = {
    log: resolve(a.log), ref: REF, cand: CAND, refPatch: refPatch ? (a.refpatch || "sunref.json beside the candidate") : null, deadRegs: !!a.deadregs,
    compared, lastIter, reads: cp, refReads: ref.polls, logEnd, loggedReadsChecked: logCheck.ok + logCheck.bad, loggedReadsReached: logged, loggedReadsTotal: rlog.size,
    seeded: seededN, deadN: cand.deadN, wall, gameMinutes: +gameMin.toFixed(2), candEmuSecs: cand.emuSecs, stops: cand.stops,
    divergence: div, after, controlFlow: cfDiv, brks: { ref: refBrks, cand: candBrks }, findings,
};
if (a.out && cand.covBoot) {
    // (ELKCOVBOOT=1: the boot's map, as a bootcov session beside OUT: OUT-boot)
    const B = `${a.out}-boot`, d = cand.covBoot, N = 0x50000;
    mkdirSync(B, { recursive: true });
    writeFileSync(`${B}/vis-cand-docked.bin.gz`, gzipSync(d.subarray(0, N))); writeFileSync(`${B}/vis-op-cand-docked.bin.gz`, gzipSync(d.subarray(N, 2 * N)));
    if (cand.cov) writeFileSync(`${B}/elkbanks.json`, JSON.stringify(cand.cov.banks));
    writeFileSync(`${B}/summary.json`, JSON.stringify({ bootcov: true, kind: "electron" }));
}
if (a.out && cand.cov) {
    // (ELKCOV=1: the visit maps, as agentplay's Model B ones: vis-cand-flight/docked, the
    // opcodes at the first visits, and the roles' banks, for icov.mjs)
    mkdirSync(a.out, { recursive: true });
    const d = cand.cov.data, N = 0x50000;
    ["flight", "docked"].forEach((p, k) => {
        writeFileSync(`${a.out}/vis-cand-${p}.bin.gz`, gzipSync(d.subarray(k * N, (k + 1) * N)));
        writeFileSync(`${a.out}/vis-op-cand-${p}.bin.gz`, gzipSync(d.subarray(2 * N + k * N, 2 * N + (k + 1) * N)));
    });
    writeFileSync(`${a.out}/elkbanks.json`, JSON.stringify(cand.cov.banks));
}
// (ELKSCREEN=1: the candidate's screen buffers hashed at each MLOOP, elib's opts.screen, one
// line an iteration in OUT/screens.txt, to compare two Electron builds' pictures over a log)
if (a.out && cand.screens && process.env.ELKSCREEN) { mkdirSync(a.out, { recursive: true }); writeFileSync(`${a.out}/screens.txt`, cand.screens.join("\n") + "\n"); }
if (a.out) { mkdirSync(a.out, { recursive: true }); writeFileSync(`${a.out}/summary.json`, JSON.stringify(summary, null, 1)); }
console.log(`reference reproduced the log: ${logCheck.ok} of ${logCheck.ok + logCheck.bad} logged reads reached matched (kind, routine, iteration); reads at the last compared iteration ${ref.iterInfo[compared - 1]?.[0]}, log end ${logEnd ? `iteration ${logEnd.iter} read ${logEnd.polls}` : "none"}`);
if (cand.deadN && Object.keys(cand.deadN).length) console.log(`cand: registers scrambled after ${Object.entries(cand.deadN).map(([n, c]) => n + " " + c).join(", ")}`);
console.log(`BRKs: ref ${refBrks.length} [${refBrks.map(b => b.msg).join("; ")}], cand ${candBrks.length} [${candBrks.map(b => b.msg).join("; ")}]; seeded ${seededN} bytes`);
const complete = compared === lastIter + 1;
console.log(`EREPLAY ${bad.length ? "FINDINGS" : complete ? "CLEAN" : "INCOMPLETE"}: ${compared} iterations compared (to ${lastIter}), ${cp} reads, ${gameMin.toFixed(2)} game minutes in ${(wall / 60).toFixed(2)} wall minutes (${(gameMin / (wall / 60)).toFixed(2)} game min per wall min)${div ? `, first divergence at iteration ${div.iter}` : ""}`);
process.exit(bad.length || !complete ? 1 : 0);
