"""M3.5 routed-board quality: net lengths, vias and differential-pair skew (no KiCad needed)."""
from hardforge.route import quality

PCB = """(kicad_pcb
	(net 0 "")
	(net 1 "/USB_DP")
	(net 2 "/USB_DN")
	(net 3 "/CANH")
	(net 4 "/CANL")
	(segment (start 0 0) (end 10 0) (width 0.2) (layer "F.Cu") (net 1) (uuid "a"))
	(segment (start 0 1) (end 10 1) (width 0.2) (layer "F.Cu") (net 2) (uuid "b"))
	(segment (start 10 1) (end 10 6) (width 0.2) (layer "F.Cu") (net 2) (uuid "c"))
	(via (at 10 6) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 2) (uuid "d"))
	(segment (start 0 2) (end 3 6) (width 0.2) (layer "B.Cu") (net 3) (uuid "e"))
	(segment (start 0 3) (end 30 3) (width 0.2) (layer "B.Cu") (net 4) (uuid "f"))
)
"""


def test_lengths_vias_and_skew(tmp_path):
    p = tmp_path / "b.kicad_pcb"
    p.write_text(PCB)
    st = quality.net_stats(p)
    assert st["USB_DP"] == {"length_mm": 10.0, "vias": 0, "segments": 1}
    assert st["USB_DN"]["length_mm"] == 15.0 and st["USB_DN"]["vias"] == 1
    rules = [{"type": "diff_pair", "nets": ["USB_DP", "USB_DN"], "max_skew_mm": 3.8},   # high speed
             {"type": "diff_pair", "nets": ["CANH", "CANL"]},
             {"type": "diff_pair", "nets": ["CANH", "CANL"], "max_skew_mm": 30}]
    usb, can, can_tol = quality.diff_pairs(p, rules)
    assert usb["skew_mm"] == 5.0 and usb["max_skew_mm"] == 3.8 and not usb["ok"]
    fs = quality.diff_pairs(p, [{"type": "diff_pair", "nets": ["USB_DP", "USB_DN"]}])[0]
    assert fs["max_skew_mm"] == 20.0 and fs["ok"]                                  # full-speed default
    assert can["max_skew_mm"] is None and can["ok"]                                # no limit: report only
    assert can_tol["skew_mm"] == 25.0 and can_tol["ok"]
    assert quality.net_points(p, ["USB_DN"]) == [(0.0, 1.0), (10.0, 1.0), (10.0, 6.0)]


def test_pair_coupling(tmp_path):
    p = tmp_path / "b.kicad_pcb"
    p.write_text(PCB)
    assert quality.coupling(p, "USB_DP", "USB_DN") == 0.0            # 1 mm apart: not side by side
    assert quality.coupling(p, "USB_DP", "USB_DN", gap=1.0) == 1.0
    assert quality.coupling(p, "USB_DN", "USB_DP", gap=1.0) == 0.67   # the 5 mm leg runs alone
    assert quality.coupling(p, "CANH", "CANL") == 0.3                  # crossing: only near the crossing
    assert quality.diff_pairs(p, [{"type": "diff_pair", "nets": ["USB_DP", "USB_DN"]}])[0]["coupled"] == 0.0


def test_kicad10_inline_net_names(tmp_path):
    # KiCad 10 boards drop the net table and name nets inline on tracks, vias and pads
    p = tmp_path / "b.kicad_pcb"
    p.write_text('(kicad_pcb (version 20260206)\n'
                 ' (footprint "L" (at 0 0) (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "/SW"))\n'
                 '  (pad "2" smd rect (at 2 0) (size 1 1) (layers "F.Cu") (net "/SW")))\n'
                 ' (segment (start 0 0) (end 3 4) (width 0.2) (layer "F.Cu") (net "/SW") (uuid "a"))\n'
                 ' (via (at 3 4) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "/SW") (uuid "b")))\n')
    s = quality.net_stats(p)
    assert s["SW"] == {"length_mm": 5.0, "vias": 1, "segments": 1}
    assert quality.net_points(p, ["SW"]) == [(0.0, 0.0), (3.0, 4.0)]
    from hardforge.eda import sexpr as S
    assert quality._pads_per_net(S.parse(p.read_text())) == {"SW": 2}
