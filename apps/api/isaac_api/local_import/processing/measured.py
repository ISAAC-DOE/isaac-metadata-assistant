"""WHAT THE MEASURED DATA ITSELF STATES OR CHECKS, per group (slice 5e, DEC-104; ``isaac.xas.v1``).

Measured, defined quantities and consistency evidence only (CLAUDE.md section 5): no scientific interpretation, no
correction (never a self-absorption or dead-time correction), no scan dropped by anything here. Each block is computed
from the group's own scans and curve after the merge, outside every hashed output file (as the quick-merge comparison
is), so it never moves a run id. Measured on six real beamtimes on 28 Nov 2026 (the numbers quoted are from that
study; no real data or name is in this repository):

* :func:`scan_rows`: each scan's acquisition settings as its own header states them (the attenuator ``filter``, the
  emission analyser ``emiss``, the I0 amplifier gain) and its I0 count rate per second (median I0 / count time). The
  attenuator sits before I0 at the beamline measured, so I0's rate separated the filter settings by large factors
  there (about 3e5, 1.8e5, 5e4 and 8e3 per s at filters 0, 10, 20 and 35); the ladder is derived per beamtime from the
  data (:mod:`..data_checks`), never written here.
* :func:`gain_block`: the I0 amplifier gain of the kept scans (their ``i0gain`` data column, else a positive ``#P``
  value; never an ``srs*g`` code), and whether it changes inside the group. A
  gain change scales the raw IF/I0, so the raw edge step, and leaves the normalised curve as it is. In the study one
  sample's series changed gain between groups (the edge step doubled); the logbook confirmed it.
* :func:`emission_block`: the emission analyser setting the kept scans state and its detuning from the absorber's
  tabulated emission line (``readers/xray_tables.json``): an acquisition condition, never a correction.
* :func:`white_line_block`: the white-line energy and intensity of the merged normalised curve, for L3 edges only
  (valid on 334 of 334 Ir and Pt L3 groups in the study; at a Ti K edge the window failed in 21 of 28 groups, so K
  edges are excluded), and never where the maximum sits on the window's edge.
* :func:`per_scan_block`: each aligned scan's E0 and white line (the scan mapped onto the merged curve's
  normalisation by one scale and offset), for the scan-to-scan scatter behind the uncertainties and the logbook
  check.
* :func:`e0_uncertainty`: E0's sigma from the grid step at the edge and the scan-to-scan spread.
"""

from __future__ import annotations

import math
import re
import statistics
from typing import Any, Mapping, Sequence

#: the rule id each block names
RULE_ID = "isaac.xas.measured_checks.v1"
#: the white-line window around the tabulated edge (the engine's WL_RANGE_EV, the study's window)
WL_WINDOW_EV = (-5.0, 20.0)
#: the edges the white-line descriptors are computed for (the study: valid on every Ir and Pt L3 group; a K edge's
#: maximum in this window is not its white line in 21 of 28 Ti K groups)
WL_EDGES = ("L3",)
#: the points on each side of the maximum the parabola is fitted through (5 points in all)
WL_FIT_HALF = 2
#: the I0 amplifier gain: a DATA COLUMN first (median per scan; the real files of two beamlines carry the gain there,
#: 1e-9, 2e-9 A/V), else a SPEC #P key. Zero or negative is NOT a gain (``srs0g=0``, ``I0gain=0`` on those #P lines),
#: and an ``srs*g`` key is never read: a nonzero one may be a sensitivity CODE, not A/V (independent review on the
#: real beamtimes, 28 Nov 2026)
GAIN_COLUMNS = ("i0gain", "I0gain", "i0_gain")
GAIN_KEYS = ("i0gain", "I0gain", "i0_gain")
#: how the gain is assumed to act, said wherever a gain scales a number
GAIN_ASSUMPTION = ("assuming the stated gain is the I0 amplifier's sensitivity in A/V, so the I0 reading scales as one "
                   "over it")
#: the header keys a scan row reads
FILTER_KEY = "filter"
EMISSION_KEYS = ("emiss", "emission")
#: two gains closer than this fraction are one setting
GAIN_TOLERANCE = 1e-6
#: the emission settings of the kept scans agree when within this (eV): core.SEL_SETUP_KEYS' tolerance
EMISSION_TOLERANCE_EV = 0.1
#: the tabulated lines an emission setting is compared with: the lines filling the absorber edge's core hole
EMISSION_LINE_TOLERANCE_EV = 2.0

NO_CORRECTION = "no self-absorption, dead-time or emission-detuning correction is applied"

_POSITION_LINE = re.compile(r"^#P(\d+)\s*(.*)$")
_KEY_VALUE = re.compile(r"(?<![\w.])([A-Za-z_][\w.]*)=(-?[0-9.]+(?:[eE][-+]?\d+)?)")


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def header_values(header_lines: Sequence[str] | None, motor_lines: Sequence[str] | None, keys: Sequence[str]) -> dict:
    """``{key: number}`` for each of ``keys`` a scan's SPEC header states: from keyed ``#P`` lines (``filter=20``)
    first, else from its ``#P<i>`` values named by the file's ``#O<i>`` motor names (``bl15.spec``'s pairing rule,
    as the spot reader uses it). A key the header does not state is absent."""
    want = set(keys)
    out: dict[str, float] = {}
    for line in header_lines or ():
        text = str(line).strip()
        if not text.startswith("#P"):
            continue
        for k, v in _KEY_VALUE.findall(text):
            if k in want and k not in out and (x := _f(v)) is not None:
                out[k] = x
    if want <= set(out):
        return out
    from ...bl15.spec import motor_name_lines, pair_motor_positions

    lines = [str(x).strip() for x in motor_lines or ()]
    positions = [x for x in lines if _POSITION_LINE.match(x) and not _KEY_VALUE.search(x)]
    names = motor_name_lines(lines) if positions else {}
    for line in positions:
        m = _POSITION_LINE.match(line)
        pairs = pair_motor_positions(names.get(int(m.group(1))), m.group(2).split())
        for k, v in pairs or ():
            if k in want and k not in out and (x := _f(v)) is not None:
                out[k] = x
    return out


def _first(values: Mapping[str, float], keys: Sequence[str]) -> tuple[str | None, float | None]:
    for k in keys:
        if k in values:
            return k, values[k]
    return None, None


def gain_column(table, np) -> tuple[str | None, float | None]:
    """``(column, median)`` of the scan's I0 gain DATA column (:data:`GAIN_COLUMNS`), ``(None, None)`` without one or
    when its median is not a positive finite number."""
    for c in GAIN_COLUMNS:
        try:
            has = table.has(c)
        except Exception:  # noqa: BLE001
            has = False
        if not has:
            continue
        v = np.asarray(table.columns[c], float)
        v = v[np.isfinite(v)]
        med = float(np.median(v)) if v.size else None
        return (c, med) if med is not None and med > 0 else (None, None)
    return None, None


def _scan_gain(r: Mapping, h: Mapping[str, float]) -> tuple[str | None, float | None]:
    """The scan's I0 gain: its data column's median (``rec["i0_gain_column"]``), else a positive #P value."""
    col = r.get("i0_gain_column")
    if isinstance(col, (tuple, list)) and len(col) == 2 and col[1] is not None and col[1] > 0:
        return f"the {col[0]} column (median over the scan)", float(col[1])
    for k in GAIN_KEYS:
        if k in h and h[k] > 0:
            return f"#P {k}", h[k]
    return None, None


def scan_rows(recs: Sequence[Mapping], kept_ids: set, np) -> list[dict]:
    """One row per read scan (kept or not): its id, run, number, start time (``#D``, local, as written), the header's
    filter, emission setting and I0 gain, and the I0 count rate (median of I0 / count time over the scan; ``None``
    without a count-time column)."""
    rows = []
    for r in recs:
        h = header_values(r.get("header"), r.get("motor_lines"), (FILTER_KEY, *EMISSION_KEYS, *GAIN_KEYS))
        gkey, gain = _scan_gain(r, h)
        _ekey, emiss = _first(h, EMISSION_KEYS)
        rate = None
        I0, sec = r.get("I0"), r.get("sec")
        if I0 is not None and sec is not None:
            with np.errstate(all="ignore"):
                q = np.asarray(I0, float) / np.asarray(sec, float)
            ok = np.isfinite(q) & (np.asarray(sec, float) > 0)
            if ok.sum() >= 3:
                rate = float(np.median(q[ok]))
        t = r.get("time")
        rows.append({"scan_id": r["scan_id"], "run": r.get("stem"), "scan": r.get("num"),
                     "time_local": t.isoformat() if t is not None else None, "kept": r["scan_id"] in kept_ids,
                     "filter": h.get(FILTER_KEY), "emission_eV": emiss, "i0_gain": gain, "i0_gain_key": gkey,
                     "i0_per_s": round(rate, 1) if rate is not None else None,
                     "i0_median": round(float(np.median(np.asarray(I0, float))), 1) if I0 is not None else None})
    return rows


def _fmt_gain(g: float) -> str:
    return f"{g:.3g}"


def gain_block(rows: Sequence[Mapping]) -> dict:
    """The I0 gain the KEPT scans' headers state: ``{stated, key, scans_stating, changes_within, statement}``."""
    kept = [x for x in rows if x.get("kept")]
    vals = [x["i0_gain"] for x in kept if x.get("i0_gain") is not None]
    distinct: list[float] = []
    for v in vals:
        if not any(abs(v - d) <= GAIN_TOLERANCE * max(abs(d), 1e-300) for d in distinct):
            distinct.append(v)
    key = next((x["i0_gain_key"] for x in kept if x.get("i0_gain_key")), None)
    out = {"rule_id": RULE_ID, "stated": sorted(distinct) or None, "key": key,
           "scans_stating": f"{len(vals)} of {len(kept)} kept scans", "changes_within": len(distinct) > 1}
    if not distinct:
        out["statement"] = None
    elif len(distinct) == 1:
        out["statement"] = f"I0 amplifier gain ({key}): {_fmt_gain(distinct[0])} ({out['scans_stating']})."
    else:
        per = {(_fmt_gain(d)): [x["scan"] for x in kept if x.get("i0_gain") is not None
                                and abs(x["i0_gain"] - d) <= GAIN_TOLERANCE * max(abs(d), 1e-300)] for d in distinct}
        out["by_gain"] = {g: s for g, s in per.items()}
        out["statement"] = ("The I0 amplifier gain changes inside this group (" + "; ".join(
            f"{g} for scan(s) {', '.join(str(s) for s in ss)}" for g, ss in per.items())
            + f", from {key}). A gain change scales the raw IF/I0 and so the raw edge step ({GAIN_ASSUMPTION}); "
              "the normalised curve is unaffected. Nothing is corrected.")
    return out


def _tabulated_lines(element: str | None, edge: str | None) -> list[dict]:
    from ..readers import xray_tables as XT

    if not element or not edge:
        return []
    lines = (XT.tables().get("lines") or {}).get(element) or {}
    return [{"line": name, "energy_eV": float(e), "edge": level} for name, (e, level) in lines.items() if level == edge]


def emission_block(rows: Sequence[Mapping], absorber: Mapping) -> dict | None:
    """The emission analyser setting the kept scans state, and its detuning from the nearest tabulated line that fills
    the absorber edge's core hole: ``None`` when no kept scan states one."""
    from ..readers import xray_tables as XT

    kept = [x for x in rows if x.get("kept")]
    vals = [x["emission_eV"] for x in kept if x.get("emission_eV") is not None]
    if not vals:
        return None
    lo, hi = min(vals), max(vals)
    out: dict = {"rule_id": RULE_ID, "scans_stating": f"{len(vals)} of {len(kept)} kept scans",
                 "min_eV": lo, "max_eV": hi, "agree": hi - lo <= EMISSION_TOLERANCE_EV}
    if not out["agree"]:
        out["statement"] = (f"The kept scans state different emission analyser settings ({lo:g}-{hi:g} eV, "
                            f"{out['scans_stating']}): no one setting is stated for the curve.")
        return out
    stated = statistics.median(vals)
    out["stated_eV"] = round(stated, 3)
    el, ed = absorber.get("element"), absorber.get("edge")
    lines = sorted(_tabulated_lines(el, ed), key=lambda x: abs(x["energy_eV"] - stated))
    near = [x for x in lines if abs(x["energy_eV"] - stated) <= EMISSION_LINE_TOLERANCE_EV]
    said = f"Emission analyser setting (emiss, as the headers state it): {stated:g} eV ({out['scans_stating']})"
    if near:
        ln = near[0]
        out.update(line=f"{el} {ln['line']}", tabulated_eV=ln["energy_eV"],
                   detuning_eV=round(stated - ln["energy_eV"], 3), table_source=XT.source())
        said += (f"; the tabulated {el} {ln['line']} line is {ln['energy_eV']:g} eV, so the setting is "
                 f"{stated - ln['energy_eV']:+.2f} eV from it ({XT.source()}). Stated as an acquisition condition; "
                 + NO_CORRECTION + ".")
    else:
        out["line"] = None
        said += (f"; no tabulated {el or '?'} {ed or '?'} emission line lies within {EMISSION_LINE_TOLERANCE_EV:g} eV "
                 "of it, so no detuning is stated.")
    out["statement"] = said
    return out


def _parabola_vertex(E, y, k: int, np) -> tuple[float, bool]:
    """``(energy, fitted)``: the vertex of a parabola through the points ``k-2..k+2`` (sub-grid), or ``E[k]`` when the
    fit does not open downward or its vertex leaves those points."""
    lo, hi = max(0, k - WL_FIT_HALF), min(len(E), k + WL_FIT_HALF + 1)
    if hi - lo >= 3:
        c = np.polyfit(E[lo:hi] - E[k], y[lo:hi], 2)
        if c[0] < 0:
            x = -c[1] / (2 * c[0])
            if abs(x) <= (E[hi - 1] - E[lo]) / 2:
                return float(E[k] + x), True
    return float(E[k]), False


def white_line_of(E, n, E_edge: float, np) -> dict:
    """The white line of one normalised curve: ``{energy_eV, intensity, at_window_edge, fitted, points}`` or
    ``{why_not}``. Energy: the sub-grid parabola vertex at the curve's maximum in the window; intensity: the curve's
    maximum there (the grid point, as the engine's white-line height)."""
    E = np.asarray(E, float)
    n = np.asarray(n, float)
    m = (E >= E_edge + WL_WINDOW_EV[0]) & (E <= E_edge + WL_WINDOW_EV[1]) & np.isfinite(n)
    if m.sum() < 2 * WL_FIT_HALF + 1:
        return {"why_not": f"fewer than {2 * WL_FIT_HALF + 1} points in the window"}
    Ei, ni = E[m], n[m]
    k = int(np.argmax(ni))
    if k == 0 or k == Ei.size - 1:
        return {"why_not": (f"the maximum sits on the window's {'low' if k == 0 else 'high'} edge "
                            f"({Ei[k]:.2f} eV), so it is no peak inside the window"), "at_window_edge": True}
    e, fitted = _parabola_vertex(Ei, ni, k, np)
    return {"energy_eV": e, "intensity": float(ni[k]), "fitted": fitted, "at_window_edge": False,
            "points": int(Ei.size)}


def per_scan_block(kept_and_dropped: Sequence[Mapping], ok, E, y, nm: Mapping, absorber: Mapping, xafs, np) -> list[dict]:
    """Each ALIGNED scan's E0 (larch ``find_e0`` on its own IF/I0, on the merge grid) and, at an L3 edge, its white
    line: the scan's IF/I0 mapped onto the merged curve by one least-squares scale and offset, then normalised with
    the merged curve's background and step, so only its SHAPE differs."""
    E_edge = _f(absorber.get("E_edge_eV"))
    bg, A = nm.get("bg"), _f(nm.get("A_edge"))
    l3 = str(absorber.get("edge")) in WL_EDGES
    out = []
    for r in kept_and_dropped:
        a = r.get("aligned")
        if a is None:
            continue
        with np.errstate(all="ignore"):
            ys = (np.asarray(a.IF, float) / np.asarray(a.I0, float))[ok]
        row: dict = {"scan_id": r["scan_id"], "run": r.get("stem"), "scan": r.get("num"), "e0_eV": None,
                     "white_line_eV": None, "white_line_intensity": None}
        fin = np.isfinite(ys) & np.isfinite(y)
        if fin.sum() >= 10:
            try:
                e = _f(xafs.find_e0(E[fin], ys[fin]))
                row["e0_eV"] = round(e, 3) if e is not None else None
            except Exception:  # noqa: BLE001 - no E0 for this scan: it takes no part in the spread
                row["e0_eV"] = None
            if l3 and E_edge is not None and bg is not None and A:
                M = np.c_[y[fin], np.ones(int(fin.sum()))]
                coef, *_ = np.linalg.lstsq(M, ys[fin], rcond=None)
                if coef[0] > 0:
                    ns = np.full(E.size, np.nan)
                    ns[fin] = ((ys[fin] - coef[1]) / coef[0] - np.asarray(bg, float)[fin]) / A
                    wl = white_line_of(E, ns, E_edge, np)
                    if "energy_eV" in wl:
                        row["white_line_eV"] = round(wl["energy_eV"], 3)
                        row["white_line_intensity"] = round(wl["intensity"], 4)
        out.append(row)
    return out


def _scatter(values: Sequence[float]) -> tuple[float | None, float | None, int]:
    """``(sd, standard error, n)`` of ``values`` (sd and se ``None`` below two values)."""
    v = [x for x in values if x is not None]
    if len(v) < 2:
        return None, None, len(v)
    sd = statistics.stdev(v)
    return sd, sd / math.sqrt(len(v)), len(v)


def _grid_step_at(E, x: float, np) -> float | None:
    E = np.asarray(E, float)
    k = int(np.argmin(np.abs(E - x)))
    steps = np.diff(E[max(0, k - 2):k + 3])
    return float(np.median(steps)) if steps.size else None


def white_line_block(E, norm, absorber: Mapping, nm: Mapping, per_scan: Sequence[Mapping], kept_ids: set, np) -> dict:
    """The white-line descriptors' block: ``applies`` with the values, their sigmas (scan-to-scan) and definitions, or
    ``applies: false`` with ``why_not``."""
    el, ed, E_edge = absorber.get("element"), absorber.get("edge"), _f(absorber.get("E_edge_eV"))
    out: dict = {"rule_id": RULE_ID, "window_eV": list(WL_WINDOW_EV), "edge": f"{el} {ed}" if el and ed else None}
    if ed not in WL_EDGES:
        out.update(applies=False, why_not=(f"a {el or '?'} {ed or '?'} edge: the white-line descriptors are computed at "
                                           "L3 edges only (at a K edge the maximum in this window is often not a white "
                                           "line: it failed in 21 of 28 Ti K groups measured)"))
        return out
    if E_edge is None or norm is None:
        out.update(applies=False, why_not="no tabulated edge or normalised curve")
        return out
    wl = white_line_of(E, norm, E_edge, np)
    if "energy_eV" not in wl:
        out.update(applies=False, why_not=wl["why_not"])
        return out
    kept = [x for x in per_scan if x["scan_id"] in kept_ids]
    sd_e, se_e, n_e = _scatter([x.get("white_line_eV") for x in kept])
    sd_h, se_h, n_h = _scatter([x.get("white_line_intensity") for x in kept])
    step = _grid_step_at(E, wl["energy_eV"], np)
    unc = nm.get("uncertainty") or {}
    out.update(applies=True, energy_eV=round(wl["energy_eV"], 3), intensity=round(wl["intensity"], 4),
               fitted=wl["fitted"], grid_step_eV=round(step, 3) if step else None,
               energy_sd_eV=round(sd_e, 4) if sd_e is not None else None,
               energy_sigma_eV=round(se_e, 4) if se_e is not None else None,
               intensity_sd=round(sd_h, 4) if sd_h is not None else None,
               intensity_sigma=round(se_h, 4) if se_h is not None else None,
               scans=n_e, window_intensity_min=unc.get("white_line_min"), window_intensity_max=unc.get("white_line_max"),
               window_variants=unc.get("white_line_windows_tried"))
    window = f"{WL_WINDOW_EV[0]:+g} to {WL_WINDOW_EV[1]:+g} eV from the tabulated {el} {ed} edge ({E_edge:g} eV)"
    out["energy_definition"] = (
        f"White-line energy: the sub-grid vertex of a parabola through the 5 points around the maximum of the merged, "
        f"normalised curve in the window {window}; {NO_CORRECTION}.")
    out["intensity_definition"] = (
        f"White-line intensity: the maximum of the merged, normalised curve (Victoreen background + McMaster step, "
        f"the post-edge not flattened) in the window {window}, in edge-step units; {NO_CORRECTION}.")
    out["energy_sigma_said"] = (
        (f"Sigma is the scan-to-scan standard deviation of {n_e} kept scans' white-line energies "
         f"({sd_e:.3f} eV) over the square root of {n_e} (each scan mapped onto this curve's normalisation)"
         + (f"; the grid step there is {step:.2f} eV" if step else "") + "; the energy reference's own uncertainty "
         "is not included.") if se_e is not None else
        "Not reported: fewer than two kept scans give a white line, so there is no scan-to-scan scatter.")
    wmin, wmax = unc.get("white_line_min"), unc.get("white_line_max")
    out["intensity_sigma_said"] = (
        ((f"Sigma is the scan-to-scan standard deviation of {n_h} kept scans' white-line intensities ({sd_h:.4f}) over "
          f"the square root of {n_h}.") if se_h is not None else
         "No scan-to-scan sigma: fewer than two kept scans give a white line.")
        + (f" The normalisation window moves it {wmin:.3f}-{wmax:.3f} over {unc.get('white_line_windows_tried')} window "
           "choices (a systematic, not in sigma)." if isinstance(wmin, (int, float)) and isinstance(wmax, (int, float))
           else ""))
    return out


def e0_uncertainty(E, e0: float, per_scan: Sequence[Mapping], kept_ids: set, np) -> dict:
    """E0's sigma: the grid step at E0 (find_e0 returns a grid point: a uniform quantisation, step / sqrt 12) and the
    kept scans' own E0s' scatter (sd / sqrt n), added in quadrature; ``sigma_eV`` ``None`` when neither is known."""
    step = _grid_step_at(E, e0, np)
    sd, se, n = _scatter([x.get("e0_eV") for x in per_scan if x["scan_id"] in kept_ids])
    q = step / math.sqrt(12) if step else None
    parts = [x for x in (q, se) if x is not None]
    sigma = math.sqrt(sum(x * x for x in parts)) if parts else None
    said = ("E0 sigma " + (f"{sigma:.3f} eV" if sigma is not None else "not reported") + ": "
            + "; ".join(x for x in (
                f"the grid step at E0 is {step:.3f} eV (a grid point: step / sqrt(12) = {q:.3f} eV)" if q is not None else "",
                (f"{n} kept scans' own E0s scatter by {sd:.3f} eV (standard deviation; / sqrt({n}) = {se:.3f} eV)"
                 if se is not None else f"only {n} kept scan(s) give an E0 of their own, so no scan-to-scan spread"))
                if x)
            + ("; added in quadrature" if len(parts) == 2 else "")
            + ". A competing derivative maximum on a rising white line, and the energy reference, are not included.")
    return {"rule_id": RULE_ID, "sigma_eV": round(sigma, 4) if sigma is not None else None,
            "grid_step_eV": round(step, 4) if step else None, "scan_sd_eV": round(sd, 4) if sd is not None else None,
            "scans": n, "statement": said}
