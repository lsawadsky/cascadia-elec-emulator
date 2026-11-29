#!/usr/bin/env python3
"""Extract connectivity (netlist, connector tables, MCU pin tables) from Altium SchDoc projects.

Usage (run with the repo venv, isolated mode):
    .venv/bin/python -I tools/altium_extract.py [--src reference/altium] [--out reference/boards] [BOARD ...]

Per board writes <out>/<BOARD>/netlist.json and <out>/<BOARD>/connectors.md.

Approximations (good enough for connector / MCU pins, not a full Altium ERC):
  * Wires are polylines; a pin electrical end / net label / port / power port / junction / wire vertex
    lying on a wire segment joins that wire.  Wire interiors crossing without a junction do not join.
  * Power ports are global by text; ports and sheet entries are global by name within a project.
  * Net labels are global by name within a project (the designs join sheets through signal harnesses
    whose members are matched by label name, which cannot be resolved otherwise).
  * Hidden pins (PinConglomerate bit 0x04) connect to the global net named like the pin.
"""
import argparse
import json
import os
import re
import struct
import sys
from collections import defaultdict

import olefile

BOARDS = {
    "STR": "E_PAS_STR_Rev4.0", "DRD": "E_PAS_DRD_Rev2.1", "TEL": "E_PAS_TEL_Rev3.1",
    "MDI": "E_PAS_MDI_Rev2.1", "SUPP": "E_PAS_SUPP_Rev2.0", "HORN": "E_PAS_HORN2.0",
    "IMU": "E_PAS_IMU_REV_1.0", "GPS": "E_PAS_GPS_Rev1", "RTD": "E_PAS_RTD_Rev1.0",
    "DFB": "E_PAS_DFB_REV2.0", "BYPASSDIODE": "E_PAS_BYPASSDIODE_Rev4.0",
    "CEL": "E_PAS_CEL_Rev1.0", "VCU": "E_PAS_VCU_Rev1.0", "IMD": "E_BMS_IMD_REV1_1",
    "MST": "E_BMS_Master_V4_Rev1.1", "SHUNT": "E_BMS_SHUNT_BREAKOUT",
    "SLAVE": "E_BMS_Slaveboard_V4_Rev_2.1", "HVC": "E_BMS_HVC_REV1_1", "DIST": "E_BMS_DIST_V4_Rev1.1",
    "JCT": "E_BMS_JCT_V4", "POS_BOARD": "E_BTM_PositiveBoard_Rev2.0", "NEG_BOARD": "E_BTM_NegativeBoardRev1.1",
    "MODULE_BOARD": "E_BTM_ModuleBoard_Postive_Odd_Test_Rev3",
}

TOL = 0.6  # schematic units (10 mil) tolerance for point-on-segment tests


# ---------------------------------------------------------------- parsing
def parse_records(path):
    """Return list of dicts (case-insensitive keys lowered) for each text record in FileHeader."""
    ole = olefile.OleFileIO(path)
    try:
        data = ole.openstream("FileHeader").read()
    finally:
        ole.close()
    out, i = [], 0
    while i + 4 <= len(data):
        n = struct.unpack("<I", data[i:i + 4])[0]
        flag, n = n >> 24, n & 0xFFFFFF
        i += 4
        body = data[i:i + n]
        i += n
        if flag != 0:
            out.append({})  # binary record keeps indices aligned
            continue
        s = body.rstrip(b"\0").decode("latin1")
        rec = {}
        for part in s.split("|"):
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            rec[k.lower()] = v
        for k in [k for k in rec if k.startswith("%utf8%")]:
            try:
                rec[k[6:]] = rec[k].encode("latin1").decode("utf-8")
            except Exception:
                pass
        out.append(rec)
    return out


def num(rec, key, default=0.0):
    v = rec.get(key.lower())
    if v in (None, ""):
        base = default
    else:
        try:
            base = float(v)
        except ValueError:
            base = default
    fr = rec.get(key.lower() + "_frac")
    if fr:
        try:
            base += float(fr) / 100000.0
        except ValueError:
            pass
    return base


def clean_name(s):
    return (s or "").replace("\\", "").strip()


class UF:
    def __init__(self):
        self.p = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def pkey(sheet, x, y):
    return ("pt", sheet, int(round(x)), int(round(y)))


def on_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 < 1e-9:
        return abs(px - ax) <= TOL and abs(py - ay) <= TOL
    t = ((px - ax) * dx + (py - ay) * dy) / L2
    if t < -TOL / (L2 ** 0.5) or t > 1 + TOL / (L2 ** 0.5):
        return False
    cx, cy = ax + t * dx, ay + t * dy
    return abs(px - cx) <= TOL and abs(py - cy) <= TOL


def project_sheets(proj_dir):
    prj = [f for f in os.listdir(proj_dir) if f.lower().endswith(".prjpcb")]
    sheets = []
    if prj:
        with open(os.path.join(proj_dir, prj[0]), "rb") as f:
            txt = f.read().decode("latin1")
        for m in re.finditer(r"DocumentPath=([^\r\n]+\.SchDoc)", txt, re.I):
            p = m.group(1).replace("\\", "/")
            if os.path.exists(os.path.join(proj_dir, p)) and p not in sheets:
                sheets.append(p)
    if not sheets:
        sheets = sorted(f for f in os.listdir(proj_dir) if f.lower().endswith(".schdoc"))
    return sheets


def harness_signals(proj_dir):
    sigs = set()
    for f in os.listdir(proj_dir):
        if f.lower().endswith(".harness"):
            with open(os.path.join(proj_dir, f), "rb") as fh:
                for line in fh.read().decode("latin1").splitlines():
                    if "=" in line:
                        for s in line.split("=", 1)[1].split(","):
                            if s.strip():
                                sigs.add(clean_name(s))
    return sigs


# ---------------------------------------------------------------- extraction
def extract_project(proj_dir):
    sheets = project_sheets(proj_dir)
    hsig = harness_signals(proj_dir)
    parsed = {}
    for s in sheets:
        try:
            parsed[s] = parse_records(os.path.join(proj_dir, s))
        except Exception as e:  # keep going on a bad sheet
            parsed[s] = []
            print("WARN: cannot parse %s: %s" % (s, e), file=sys.stderr)
    has_symbols = any(r.get("record") == "15" for recs in parsed.values() for r in recs)

    uf = UF()
    comps = {}          # designator -> dict
    pin_nodes = []      # (designator, pinnum, pinname, node_key)
    stats = defaultdict(int)
    names_by_node = defaultdict(lambda: defaultdict(set))  # filled later via uf roots

    unann = {}
    name_nodes = []     # (kind, name, node)  kind: power,label,port,entry,hidden
    for si, sheet in enumerate(sheets):
        recs = parsed[sheet]
        # recs[0] is the header record; OwnerIndex counts from the record after it
        body = recs[1:]
        wires, points, junctions = [], [], []  # points: (x,y,node)
        # components
        cinfo = {}
        for idx, r in enumerate(body):
            if r.get("record") == "1":
                cinfo[idx] = {"libref": r.get("libreference", ""),
                              "desc": r.get("componentdescription", ""),
                              "part": r.get("currentpartid", "1"),
                              "mode": r.get("displaymode", "0"),
                              "desig": None, "pins": {}}
        for idx, r in enumerate(body):
            if r.get("record") == "34":
                o = int(r.get("ownerindex", -1))
                if o in cinfo:
                    cinfo[o]["desig"] = r.get("text", "")
        for idx, r in enumerate(body):
            t = r.get("record")
            if t == "2":
                o = int(r.get("ownerindex", -1))
                c = cinfo.get(o)
                if c is None:
                    continue
                part = r.get("ownerpartid", "-1")
                if part not in ("-1", c["part"]):
                    continue
                if r.get("ownerpartdisplaymode", "0") != c["mode"]:
                    continue
                conglom = int(r.get("pinconglomerate", "0") or 0)
                x, y = num(r, "location.x"), num(r, "location.y")
                ln = num(r, "pinlength")
                rot = conglom & 3
                ex, ey = [(x + ln, y), (x, y + ln), (x - ln, y), (x, y - ln)][rot]
                dn = r.get("designator", "")
                nm = r.get("name", "")
                key = (part, dn)
                if key in c["pins"]:
                    continue
                node = ("pin", si, o, part, dn)
                c["pins"][key] = (dn, nm, node, ex, ey, bool(conglom & 4))
            elif t == "27":
                n = int(r.get("locationcount", "0") or 0)
                pts = [(num(r, "x%d" % k), num(r, "y%d" % k)) for k in range(1, n + 1)]
                if pts:
                    wires.append(pts)
            elif t == "29":
                junctions.append((num(r, "location.x"), num(r, "location.y")))
            elif t == "17":
                nm = clean_name(r.get("text", ""))
                node = ("pw", si, idx)
                x, y = num(r, "location.x"), num(r, "location.y")
                points.append((x, y, node))
                name_nodes.append(("power", nm, node))
            elif t == "25":
                nm = clean_name(r.get("text", ""))
                node = ("nl", si, idx)
                points.append((num(r, "location.x"), num(r, "location.y"), node))
                name_nodes.append(("label", nm, node))
            elif t == "18":
                if r.get("harnesstype"):
                    continue
                nm = clean_name(r.get("name", ""))
                node = ("port", si, idx)
                x, y = num(r, "location.x"), num(r, "location.y")
                w = num(r, "width")
                style = int(r.get("style", "0") or 0)
                if style >= 4:  # vertical port
                    points.append((x, y, node))
                    points.append((x, y - w, node))
                    points.append((x, y + w, node))
                else:
                    points.append((x, y, node))
                    points.append((x + w, y, node))
                name_nodes.append(("port", nm, node))
            elif t == "16":  # sheet entry
                if r.get("harnesstype"):
                    continue
                o = int(r.get("ownerindex", -1))
                sym = body[o] if 0 <= o < len(body) else {}
                sx, sy = num(sym, "location.x"), num(sym, "location.y")
                xs, ys = num(sym, "xsize"), num(sym, "ysize")
                side = int(r.get("side", "0") or 0)
                d = num(r, "distancefromtop") * 10
                if side in (0, 1):
                    ex, ey = (sx if side == 0 else sx + xs), sy - d
                else:
                    ex, ey = sx + d, (sy if side == 2 else sy - ys)
                node = ("entry", si, idx)
                points.append((ex, ey, node))
                # tolerate either vertical convention for the symbol origin
                points.append((ex, (sy - ys + d) if side in (0, 1) else ey, node))
                name_nodes.append(("entry", clean_name(r.get("name", "")), node))
        # pins -> points
        for o, c in cinfo.items():
            for (part, dn), (dn_, nm, node, ex, ey, hidden) in c["pins"].items():
                points.append((ex, ey, node))
                if hidden and nm:
                    name_nodes.append(("hidden", clean_name(nm), node))
        # wire geometry
        for pts in wires:
            first = ("w", si, id(pts))
            for (x, y) in pts:
                uf.union(first, pkey(si, x, y))
        segs = []
        for pts in wires:
            for a, b in zip(pts, pts[1:]):
                segs.append((a, b, ("w", si, id(pts))))
        allpts = [(x, y, node) for (x, y, node) in points]
        for pts in wires:
            for (x, y) in pts:
                allpts.append((x, y, ("w", si, id(pts))))
        for (jx, jy) in junctions:
            allpts.append((jx, jy, ("j", si, int(jx), int(jy))))
        for (x, y, node) in allpts:
            uf.union(node, pkey(si, x, y))
            for (a, b, wn) in segs:
                if on_seg(x, y, a[0], a[1], b[0], b[1]):
                    uf.union(node, wn)
        # junction on a wire connects all wires through it (handled above since j node joins each seg)
        for o, c in cinfo.items():
            d = c["desig"]
            if not d:
                continue
            if "?" in d or d == "*":  # unannotated: make unique per component
                unann[d] = unann.get(d, 0) + 1
                d = "%s%d" % (d, unann[d])
            ent = comps.setdefault(d, {"designator": d, "libref": c["libref"], "description": c["desc"],
                                       "pins": {}, "sheet": sheets[si]})
            for (part, dn), (dn_, nm, node, ex, ey, hidden) in c["pins"].items():
                if dn_ in ent["pins"]:
                    continue
                ent["pins"][dn_] = {"num": dn_, "name": nm, "node": node}
                pin_nodes.append((d, dn_, nm, node))

    # name joins
    for kind, nm, node in name_nodes:
        if not nm:
            continue
        if kind in ("power", "port", "entry", "hidden"):
            uf.union(node, ("name", nm))
        elif kind == "label":
            # Designs here connect sheets through signal harnesses whose members are matched by net-label
            # name, so labels are treated as global by name (harness signals and flat projects included).
            uf.union(node, ("name", nm))

    # naming
    prio = {"power": 0, "label": 1, "port": 2, "entry": 3, "hidden": 4}
    cand = defaultdict(list)
    for kind, nm, node in name_nodes:
        if nm and kind != "hidden":
            cand[uf.find(node)].append((prio[kind], nm))
    netname = {}
    for root, lst in cand.items():
        cnt = defaultdict(int)
        for p, nm in lst:
            cnt[(p, nm)] += 1
        best = sorted(cnt, key=lambda k: (k[0], -cnt[k], k[1]))[0]
        netname[root] = best[1]
    aliases = defaultdict(set)
    for root, lst in cand.items():
        for p, nm in lst:
            if nm != netname[root]:
                aliases[netname[root]].add(nm)

    # assemble
    members = defaultdict(list)
    for d, dn, nm, node in pin_nodes:
        members[uf.find(node)].append((d, dn))
    nets, auto = {}, 0
    rootname = {}
    for root, mem in members.items():
        if root in netname:
            name = netname[root]
        else:
            if len(mem) < 2:
                continue  # unconnected single pin
            m0 = sorted(mem)[0]
            name = "Net_%s_%s" % m0
        if name in nets and rootname.get(name) != root:
            name = "%s#%d" % (name, sum(1 for n in nets if n.startswith(name)))
        rootname[name] = root
        nets[name] = sorted("%s.%s" % m for m in mem)
    root_to_name = {rootname[n]: n for n in rootname}

    out_comps = []
    for d in sorted(comps, key=lambda s: (re.sub(r"\d+", "", s), int(re.sub(r"\D", "", s) or 0), s)):
        c = comps[d]
        pins = []
        for p in sorted(c["pins"].values(), key=lambda p: (0, int(p["num"])) if p["num"].isdigit() else (1, p["num"])):
            root = uf.find(p["node"])
            pins.append({"num": p["num"], "name": p["name"], "net": root_to_name.get(root)})
        out_comps.append({"designator": d, "libref": c["libref"], "description": c["description"], "pins": pins})
    return {"sheets": sheets, "components": out_comps, "nets": nets,
            "aliases": {k: sorted(v) for k, v in aliases.items()}}


# ---------------------------------------------------------------- markdown
CONN_DESIG = re.compile(r"^\(?(J|P|CN|X|CON|H)\d+", re.I)
CONN_LIB = re.compile(r"molex|header|connector|conn|jst|receptacle|micro-fit|mini-fit|deutsch|phoenix", re.I)
MCU_LIB = re.compile(r"stm32|atsam|esp32|msp430|pic\d|rp2040|atmega|nrf5", re.I)
SKIP_DESIG = re.compile(r"^(TP|MH|H\d|FID|SW|D|R|C|L|U|Q)\d", re.I)


def is_connector(c):
    d = c["designator"]
    if CONN_DESIG.match(d) and not re.match(r"^(TP|MH)", d, re.I):
        return True
    txt = c["libref"] + " " + c["description"]
    return bool(CONN_LIB.search(txt)) and not re.match(r"^(TP|MH|R|C|L|D|Q|U|F|SW|LED)\d", d, re.I)


def is_mcu(c):
    return bool(MCU_LIB.search(c["libref"] + " " + c["description"])) and re.match(r"^U", c["designator"], re.I)


def write_md(path, board, proj, data):
    L = ["# %s connectors and MCU pins" % board, "",
         "Source: `reference/altium/%s` (generated by `tools/altium_extract.py`; net names are best-effort).  " % proj,
         "Sheets: %s" % ", ".join(data["sheets"]), ""]
    conns = [c for c in data["components"] if is_connector(c)]
    mcus = [c for c in data["components"] if is_mcu(c)]
    L.append("## Connectors")
    L.append("")
    if not conns:
        L += ["(none found)", ""]
    for c in conns:
        L += ["### %s - %s" % (c["designator"], c["libref"]), "", c["description"], "",
              "| Pin | Name | Net |", "|---|---|---|"]
        for p in c["pins"]:
            L.append("| %s | %s | %s |" % (p["num"], p["name"] or "", p["net"] or "(unconnected)"))
        L.append("")
    L.append("## MCU")
    L.append("")
    if not mcus:
        L += ["(no MCU on this board)", ""]
    for c in mcus:
        L += ["### %s - %s" % (c["designator"], c["libref"]), "", c["description"], "",
              "| Pin | Name | Net |", "|---|---|---|"]
        for p in c["pins"]:
            L.append("| %s | %s | %s |" % (p["num"], p["name"] or "", p["net"] or "(unconnected)"))
        L.append("")
    with open(path, "w") as f:
        f.write("\n".join(L))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="reference/altium")
    ap.add_argument("--out", default="reference/boards")
    ap.add_argument("boards", nargs="*")
    a = ap.parse_args()
    for board in (a.boards or BOARDS):
        proj = BOARDS[board]
        pdir = os.path.join(a.src, proj)
        try:
            data = extract_project(pdir)
        except Exception as e:
            print("FAIL %s: %s" % (board, e), file=sys.stderr)
            continue
        od = os.path.join(a.out, board)
        os.makedirs(od, exist_ok=True)
        with open(os.path.join(od, "netlist.json"), "w") as f:
            json.dump({"project": proj, "components": data["components"], "nets": data["nets"],
                       "aliases": data["aliases"]}, f, indent=1)
        write_md(os.path.join(od, "connectors.md"), board, proj, data)
        npins = sum(len(c["pins"]) for c in data["components"])
        unc = sum(1 for c in data["components"] for p in c["pins"] if not p["net"])
        print("%-12s sheets=%d comps=%d pins=%d unconnected=%d nets=%d" % (
            board, len(data["sheets"]), len(data["components"]), npins, unc, len(data["nets"])))


if __name__ == "__main__":
    main()
