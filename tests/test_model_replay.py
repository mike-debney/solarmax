"""Replay recorded 5-min data through custom_components/solarmax/model.py.

Run:  PYTHONPATH=<dir with pvlib> python3 tests/test_model_replay.py <data.pkl> <latitude> <longitude>

<data.pkl> is a pandas DataFrame of 5-minute recorder statistics (UTC index)
with columns ghi, tair, m1, m2, m3 (MPPT DC power), est (old SolarMax total),
soc_max and vcurt. ARRAYS below maps each configured array to its MPPT column.
Loads model.py without Home Assistant by registering a bare package.
"""
import sys, types, pathlib, time, math
import pandas as pd, numpy as np
root = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "solarmax"
pkg = types.ModuleType("smx"); pkg.__path__ = [str(root)]; sys.modules["smx"] = pkg
from smx import model as M  # noqa: E402

ARRAYS = {"a": (21, 25, 11, "m2"), "b": (21, 25, 10, "m3"), "c": (291, 25, 11, "m1")}
df = pd.read_pickle(sys.argv[1])
df = df[df.ghi > 0]
im = M.IrradianceModel(float(sys.argv[2]), float(sys.argv[3]), altitude=60)
rows = []
t0 = time.time()
for ts, r in df.iterrows():
    irr = im.solve((ts + pd.Timedelta(minutes=2.5)).to_pydatetime(), float(r.ghi))
    out = {"ts": ts, "pv": r.m1 + r.m2 + r.m3, "old": r.est, "ghi_c": irr.ghi}
    tot = 0
    for n, (az, tilt, cnt, m) in ARRAYS.items():
        p, _ = M.array_power(M.plane_of_array(irr, tilt, az), 465, cnt, 0.90, -0.29, float(r.tair))
        out[n] = p; tot += p
    out["new"] = min(tot, 16500)
    out["curt"] = (r.soc_max >= 95 and out["pv"] > 6000) or (r.vcurt or 0) > 0
    rows.append(out)
el = (time.time() - t0) / len(df)
res = pd.DataFrame(rows).set_index("ts")
assert res[["a", "b", "c", "new", "ghi_c"]].notna().all().all(), "NaN in output"
assert (res.new >= 0).all()
ok = ~res.curt
day = res.index.tz_convert("Pacific/Auckland").date
print(f"{len(res)} samples, {el*1000:.1f} ms per update")
for c in ["old", "new"]:
    d = res[c][ok].groupby(day[ok]).sum() / res.pv[ok].groupby(day[ok]).sum()
    print(f"{c}: bias {res[c][ok].sum()/res.pv[ok].sum():.3f}  MAE {(res[c]-res.pv)[ok].abs().mean():.0f} W  daily rms {np.sqrt(((d-1)**2).mean()):.3f}")
for dt in sorted(set(day))[-4:]:
    s = day == dt
    print(dt, "actual %.1f  old %.1f  new %.1f kWh" % tuple(res[c][s].sum() / 12000 for c in ["pv", "old", "new"]))
