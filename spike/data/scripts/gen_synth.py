"""Synthetic Germany country-day at 1 Hz.

Usage: gen_synth.py OUTDIR [N_FLIGHTS=15000] [SEED=20260918]

Writes OUTDIR/points/part_*.parquet (provisional key fkey, t seconds since day origin, lat, lon,
alt_ft, on_ground, gs_kt, track_deg, vrate_fpm) and OUTDIR/flights_meta.parquet.

Model (all deterministic from SEED):
 * real airport coordinates (in-box and exterior), hub-weighted traffic
 * overflights along great circles between exterior airports, bent through a fixed set of
   airway nodes so flows converge; international arrivals/departures; domestic flights
 * departures: runway roll, straight-out, departure gate; arrivals: corner-post IAF,
   downwind/base/final on the extended runway centreline, 3 degree glide, rollout;
   optional racetrack holds at hubs
 * fillet turns with speed-dependent radius; altitude = min(climb(distance from origin),
   cruise level, descent(distance to destination)); ground speed from altitude, approach and
   wind; samples at integer seconds (1 Hz)
"""
import os, sys, time, json, math
import numpy as np
import pyarrow as pa, pyarrow.parquet as pq
from multiprocessing import Pool

LON_MIN, LON_MAX, LAT_MIN, LAT_MAX = 5.5, 15.5, 47.0, 55.5
R_E = 6371.0088
LON0, LAT0 = 10.5, 51.25
KX = R_E * math.cos(math.radians(LAT0)) * math.pi / 180.0
KY = R_E * math.pi / 180.0
KT = 1.852 / 3600.0  # km/s per knot
FT_PER_KM_3DEG = math.tan(math.radians(3.0)) * 1000.0 / 0.3048  # ft per km on a 3 deg slope

def to_xy(lon, lat):
    return (np.asarray(lon) - LON0) * KX, (np.asarray(lat) - LAT0) * KY
def to_ll(x, y):
    return x / KX + LON0, y / KY + LAT0

X_MIN, Y_MIN = to_xy(LON_MIN, LAT_MIN); X_MAX, Y_MAX = to_xy(LON_MAX, LAT_MAX)

# name, lat, lon, elev_ft, primary landing heading, P(primary), arrival runway lateral offsets km,
# departure runway lateral offsets km, alt departure runways [(heading, east km, north km, prob)],
# daily weight, hub flag
AIRPORTS = [
 ("EDDF", 50.0333,  8.5706,  364, 249, 0.75, [-0.26, 1.65], [0.26], [(180, -1.9, 0.5, 0.40)], 1250, 1),
 ("EDDM", 48.3538, 11.7861, 1487, 263, 0.70, [-1.15, 1.15], [-1.15, 1.15], [], 900, 1),
 ("EDDB", 52.3622, 13.5007,  157, 249, 0.70, [-0.95, 0.95], [-0.95, 0.95], [], 520, 1),
 ("EDDL", 51.2895,  6.7668,  147, 233, 0.75, [-0.25, 0.25], [0.25], [], 450, 1),
 ("EDDH", 53.6304,  9.9882,   53, 230, 0.70, [0.0], [0.0], [(332, 0.3, -0.5, 0.60)], 330, 1),
 ("EDDK", 50.8659,  7.1427,  302, 316, 0.60, [0.0], [0.0], [(244, 0.2, 0.2, 0.25)], 340, 1),
 ("EDDS", 48.6899,  9.2220, 1276, 253, 0.70, [0.0], [0.0], [], 260, 1),
 ("EDDN", 49.4987, 11.0780, 1046, 277, 0.70, [0.0], [0.0], [], 150, 0),
 ("EDDV", 52.4611,  9.6850,  183, 273, 0.70, [-0.75, 0.75], [-0.75, 0.75], [], 160, 0),
 ("EDDP", 51.4239, 12.2364,  465, 263, 0.70, [-1.75, 1.75], [-1.75, 1.75], [], 200, 0),
 ("EDDW", 53.0475,  8.7867,   14, 268, 0.70, [0.0], [0.0], [], 70, 0),
 ("EDDC", 51.1328, 13.7672,  755, 218, 0.60, [0.0], [0.0], [], 50, 0),
 ("EDLW", 51.5183,  7.6122,  425, 241, 0.70, [0.0], [0.0], [], 70, 0),
 ("EDDG", 52.1346,  7.6848,  160, 251, 0.70, [0.0], [0.0], [], 50, 0),
 ("EDFH", 49.9487,  7.2639, 1649, 213, 0.60, [0.0], [0.0], [], 60, 0),
 ("EDJA", 47.9888, 10.2395, 2077, 240, 0.70, [0.0], [0.0], [], 60, 0),
 ("EDSB", 48.7794,  8.0805,  408, 210, 0.60, [0.0], [0.0], [], 50, 0),
 ("EDLP", 51.6141,  8.6163,  699, 240, 0.70, [0.0], [0.0], [], 30, 0),
 ("EDDR", 49.2146,  7.1095, 1058, 270, 0.70, [0.0], [0.0], [], 25, 0),
 ("EDDE", 50.9798, 10.9581, 1036, 277, 0.70, [0.0], [0.0], [], 20, 0),
 ("EDNY", 47.6713,  9.5115, 1367, 240, 0.70, [0.0], [0.0], [], 30, 0),
 ("EDLV", 51.6024,  6.1422,  106, 270, 0.70, [0.0], [0.0], [], 50, 0),
 ("LSZH", 47.4647,  8.5492, 1416, 137, 0.80, [0.0], [0.0], [(277, 0.6, -0.3, 0.70)], 720, 1),
 ("LKPR", 50.1008, 14.2600, 1247, 243, 0.70, [0.0], [0.0], [], 400, 1),
 ("ELLX", 49.6233,  6.2044, 1234, 240, 0.70, [0.0], [0.0], [], 250, 0),
 ("LFSB", 47.5896,  7.5299,  885, 154, 0.75, [0.0], [0.0], [], 250, 0),
 ("LOWS", 47.7933, 13.0043, 1411, 155, 0.70, [0.0], [0.0], [], 60, 0),
 ("LFST", 48.5383,  7.6282,  505, 227, 0.70, [0.0], [0.0], [], 40, 0),
 ("EHBK", 50.9117,  5.7701,  375, 211, 0.70, [0.0], [0.0], [], 30, 0),
 ("LOWI", 47.2602, 11.3440, 1907, 259, 0.70, [0.0], [0.0], [], 30, 0),
 ("EPSC", 53.5847, 14.9022,   10, 311, 0.60, [0.0], [0.0], [], 15, 0),
]
LONG_HAUL_OK = {"EDDF", "EDDM", "LSZH", "EDDB", "EDDL", "LKPR"}

EXTERIOR = [
 ("EGLL",51.4700,-0.4543,100),("EGKK",51.1481,-0.1903,50),("EGSS",51.8850,0.2350,40),("EGCC",53.3537,-2.2750,35),
 ("EIDW",53.4213,-6.2701,35),("EGPH",55.9500,-3.3725,15),("LFPG",49.0097,2.5479,90),("LFPO",48.7233,2.3794,30),
 ("LFLL",45.7256,5.0811,20),("LFMN",43.6584,7.2159,25),("LFBO",43.6290,1.3638,12),("EHAM",52.3086,4.7639,95),
 ("EBBR",50.9014,4.4844,45),("LEMD",40.4719,-3.5626,45),("LEBL",41.2971,2.0785,55),("LEPA",39.5517,2.7388,60),
 ("LEMG",36.6749,-4.4991,25),("LEAL",38.2822,-0.5582,15),("GCLP",27.9319,-15.3866,15),("GCTS",28.0445,-16.5725,15),
 ("LPPT",38.7813,-9.1359,30),("LPFR",37.0144,-7.9659,10),("LPPR",41.2481,-8.6814,10),("LIRF",41.8003,12.2389,45),
 ("LIMC",45.6306,8.7281,40),("LIPZ",45.5053,12.3519,25),("LIRN",40.8860,14.2908,15),("LICC",37.4668,15.0664,10),
 ("LIME",45.6739,9.7042,15),("LOWW",48.1103,16.5697,70),("LHBP",47.4369,19.2556,35),("LROP",44.5711,26.0850,20),
 ("LBSF",42.6952,23.4062,15),("LYBE",44.8184,20.3091,15),("LDZA",45.7429,16.0688,10),("LDSP",43.5389,16.2980,12),
 ("LTFM",41.2753,28.7519,70),("LTAI",36.8987,30.8005,45),("LTFJ",40.8986,29.3092,20),("LGAV",37.9364,23.9445,30),
 ("LGIR",35.3397,25.1803,15),("LCLK",34.8751,33.6249,10),("EKCH",55.6180,12.6560,60),("ESSA",59.6519,17.9186,40),
 ("ENGM",60.1939,11.1004,35),("EFHK",60.3172,24.9633,25),("EKBI",55.7403,9.1518,10),("ESGG",57.6628,12.2798,12),
 ("EPWA",52.1657,20.9671,45),("EPKK",50.0777,19.7848,20),("EPGD",54.3776,18.4662,12),("EVRA",56.9236,23.9711,12),
 ("EYVI",54.6341,25.2858,8),("EETN",59.4133,24.8328,6),("OMDB",25.2528,55.3644,30),("OTHH",25.2731,51.6081,20),
 ("OMAA",24.4330,54.6511,8),("LLBG",32.0114,34.8867,15),("HECA",30.1219,31.4056,8),("HEGN",27.1783,33.7994,12),
 ("KJFK",40.6413,-73.7781,25),("KEWR",40.6895,-74.1745,12),("KORD",41.9742,-87.9073,12),("KIAD",38.9531,-77.4565,10),
 ("CYYZ",43.6777,-79.6248,10),("KLAX",33.9416,-118.4085,6),("KSFO",37.6213,-122.3790,6),("KBOS",42.3656,-71.0096,8),
 ("KATL",33.6407,-84.4277,6),("KMIA",25.7959,-80.2870,5),("VIDP",28.5562,77.1000,8),("VABB",19.0896,72.8656,6),
 ("VTBS",13.6900,100.7501,8),("WSSS",1.3644,103.9915,8),("VHHH",22.3080,113.9185,6),("ZBAA",40.0799,116.6031,6),
 ("ZSPD",31.1443,121.8083,6),("RJTT",35.5494,139.7798,5),("RKSI",37.4602,126.4407,5),("LSGG",46.2381,6.1090,35),
 ("LJLJ",46.2237,14.4576,8),("EPWR",51.1027,16.8858,12),("EPPO",52.4211,16.8263,10),("LZIB",48.1702,17.2127,6),
 ("EHEH",51.4501,5.3745,20),("EBCI",50.4592,4.4538,20),("EBLG",50.6374,5.4432,15),("EHRD",51.9569,4.4372,8),
 ("ENBR",60.2934,5.2181,8),("LOWG",46.9911,15.4396,5),
]

# Airway nodes: approximate positions of en-route navaids / flow convergence points (lat, lon).
NODES = np.array([
 (50.05,8.64),(50.25,8.16),(49.14,10.24),(48.99,8.58),(48.62,9.26),(48.26,11.31),(49.04,12.53),(49.65,11.15),
 (50.59,9.57),(51.51,9.11),(51.86,7.71),(52.20,8.29),(52.63,9.37),(53.68,9.59),(53.94,10.67),(52.00,11.79),
 (52.41,14.13),(51.44,12.47),(51.02,13.60),(49.99,11.64),(47.75,10.35),(48.38,8.64),(50.02,6.53),(50.87,7.50),
 (51.14,6.30),(49.85,7.37),(49.30,8.40),(50.70,10.30),(51.00,11.00),(51.90,10.30),(52.50,10.60),(53.20,11.50),
 (53.60,12.90),(54.10,12.10),(54.35,10.15),(54.60,8.90),(53.50,8.30),(53.10,7.20),(52.60,6.50),(51.20,5.90),
 (50.30,5.90),(49.30,6.00),(48.30,7.60),(47.60,8.00),(47.40,9.90),(47.50,11.90),(47.90,13.00),(48.60,13.50),
 (49.40,13.90),(50.30,12.70),(50.60,14.50),(51.50,14.80),(52.80,14.40),(54.00,14.30),(55.00,13.00),(55.00,9.50),
 (54.90,6.80),(53.80,6.30),(48.90,10.90),(49.60,9.40),(50.40,11.40),(51.30,10.10),(52.30,12.60),(53.00,10.20),
])
NODE_XY = np.stack(to_xy(NODES[:,1], NODES[:,0]), axis=1)

AIRLINES_BY_AP = {
 "EDDF": ["DLH"]*6+["CFG","TUI","EWG","RYR","UAE","BAW","AFR","THY","UAL","SIA","QTR","ACA"],
 "EDDM": ["DLH"]*6+["EWG","CFG","TUI","THY","BAW","AFR","UAE","QTR","EZY"],
 "LSZH": ["SWR"]*6+["EDW","EZY","DLH","BAW","AFR","THY","UAE"],
 "LKPR": ["CSA","RYR","WZZ","TVS","DLH","EZY","BAW","AFR"],
}
AIRLINES_GEN = ["EWG","EWG","RYR","RYR","EZY","EZY","DLH","WZZ","CFG","TUI","SXS","PGT","THY","KLM","AFR","BAW","SAS","AUA","SWR","LOT","VLG","TAP","FIN","NAX"]
AIRLINES_OVF = ["BAW","EZY","RYR","RYR","WZZ","KLM","AFR","SAS","NAX","THY","PGT","UAE","QTR","AUA","LOT","SWR","VLG","IBE","TAP","FIN","DLH","EWG","TOM","EXS","UPS","FDX","DHK","BCS","AAL","DAL","UAL","SIA","CPA","ETD","ELY","AEE","TRA","EJU","WUK","NJE"]

def gc_points(lat1, lon1, lat2, lon2, n):
    p1 = np.radians([lat1, lon1]); p2 = np.radians([lat2, lon2])
    a = np.array([math.cos(p1[0])*math.cos(p1[1]), math.cos(p1[0])*math.sin(p1[1]), math.sin(p1[0])])
    b = np.array([math.cos(p2[0])*math.cos(p2[1]), math.cos(p2[0])*math.sin(p2[1]), math.sin(p2[0])])
    om = math.acos(max(-1.0, min(1.0, float(a @ b))))
    f = np.linspace(0.0, 1.0, n)
    if om < 1e-9:
        v = np.outer(1 - f, a) + np.outer(f, b)
    else:
        v = (np.outer(np.sin((1 - f) * om), a) + np.outer(np.sin(f * om), b)) / math.sin(om)
    lat = np.degrees(np.arcsin(np.clip(v[:, 2], -1, 1))); lon = np.degrees(np.arctan2(v[:, 1], v[:, 0]))
    return lat, lon, om * R_E

def gc_dist(lat1, lon1, lat2, lon2):
    p1, l1, p2, l2 = map(math.radians, (lat1, lon1, lat2, lon2))
    h = math.sin((p2-p1)/2)**2 + math.cos(p1)*math.cos(p2)*math.sin((l2-l1)/2)**2
    return 2 * R_E * math.asin(min(1.0, math.sqrt(h)))

def in_box_xy(x, y, m=0.0):
    return (x >= X_MIN - m) & (x <= X_MAX + m) & (y >= Y_MIN - m) & (y <= Y_MAX + m)

def gc_box_segment(lat1, lon1, lat2, lon2, margin=40.0):
    """Great circle sampled every ~12 km; returns xy of the part inside the box (+margin),
    distance from the origin to the first returned point, distance from the last returned point to
    the destination, the total distance and the in-box chord length (0 if it misses the box)."""
    D = gc_dist(lat1, lon1, lat2, lon2)
    n = max(40, int(D / 12.0) + 2)
    lat, lon, D = gc_points(lat1, lon1, lat2, lon2, n)
    x, y = to_xy(lon, lat)
    # a far-side great circle can wrap; only consider samples within 3000 km of the box centre
    inb = in_box_xy(x, y)
    if not inb.any():
        return None
    idx = np.nonzero(inb)[0]
    first, last = idx[0], idx[-1]
    step = D / (n - 1)
    k = int(math.ceil(margin / step))
    i0 = max(0, first - k); i1 = min(n - 1, last + k)
    return dict(x=x[i0:i1+1], y=y[i0:i1+1], off0=i0 * step, off1=(n - 1 - i1) * step, D=D,
                chord=(last - first) * step, step=step, starts_at_origin=(i0 == 0), ends_at_dest=(i1 == n - 1))

# ---------------- performance tables ----------------
def climb_table():
    alt = 0.0; s = 0.0; t = 0.0; v = 5.0
    S = [0.0]; A = [0.0]; V = [v]
    while t < 35:  # ground roll 5 -> 150 kt
        v = 5 + 145 * (t + 1) / 35.0; s += v * KT; t += 1
        S.append(s); A.append(0.0); V.append(v)
    while alt < 43000:
        rate = np.interp(alt, [0, 5000, 10000, 20000, 30000, 38000, 43000], [3000, 2800, 2300, 1800, 1200, 700, 400])
        v = np.interp(alt, [0, 1500, 3000, 10000, 12000, 24000, 30000, 36000, 43000], [155, 195, 250, 290, 330, 400, 440, 455, 450])
        alt += rate / 60.0; s += v * KT; t += 1
        S.append(s); A.append(alt); V.append(v)
    return np.array(S), np.array(A), np.array(V)
CL_S, CL_A, CL_V = climb_table()
V_ALT_X = np.array([0, 1500, 3000, 10000, 12000, 24000, 30000, 36000, 43000], float)
V_ALT_Y = np.array([155, 195, 250, 290, 330, 400, 440, 455, 450], float)

# ---------------- geometry ----------------
def fillet_path(W, Rr):
    """W: (n,2) waypoints, Rr: (n,) turn radius at each waypoint (ends ignored). Returns dense polyline."""
    n = len(W)
    if n < 3:
        return W.copy()
    d = W[1:] - W[:-1]
    L = np.hypot(d[:, 0], d[:, 1])
    L = np.maximum(L, 1e-9)
    u = d / L[:, None]
    cross = u[:-1, 0] * u[1:, 1] - u[:-1, 1] * u[1:, 0]
    dot = u[:-1, 0] * u[1:, 0] + u[:-1, 1] * u[1:, 1]
    th = np.arctan2(cross, dot)            # turn angle at waypoint i+1
    ath = np.abs(th)
    T = np.zeros(n)
    T[1:-1] = np.where(ath > 0.008, Rr[1:-1] * np.tan(np.minimum(ath, 3.0) / 2.0), 0.0)
    tot = T[:-1] + T[1:]
    fac_seg = np.where(tot > L, L / np.maximum(tot, 1e-9) * 0.999, 1.0)
    fac = np.ones(n)
    fac[:-1] = np.minimum(fac[:-1], fac_seg); fac[1:] = np.minimum(fac[1:], fac_seg)
    T = T * fac
    out = [W[0:1]]
    for i in range(1, n - 1):
        if T[i] <= 1e-6:
            out.append(W[i:i+1]); continue
        a = th[i - 1]; r = T[i] / math.tan(abs(a) / 2.0)
        u1 = u[i - 1]
        sgn = 1.0 if a > 0 else -1.0
        p_start = W[i] - u1 * T[i]
        nrm = np.array([-u1[1], u1[0]]) * sgn
        c = p_start + nrm * r
        m = max(2, int(math.ceil(abs(a) / math.radians(3.0))) + 1)
        a0 = math.atan2(p_start[1] - c[1], p_start[0] - c[0])
        ang = a0 + np.linspace(0.0, a, m)
        out.append(np.stack([c[0] + r * np.cos(ang), c[1] + r * np.sin(ang)], axis=1))
    out.append(W[-1:])
    return np.concatenate(out, axis=0)

def hdg_vec(h):
    r = math.radians(h)
    return np.array([math.sin(r), math.cos(r)])

def snap_nodes(P, rng, snap_km=28.0):
    """Snap en-route points to airway nodes when close; drop repeats."""
    out = []; last = -1
    for p in P:
        dd = np.hypot(NODE_XY[:, 0] - p[0], NODE_XY[:, 1] - p[1])
        j = int(np.argmin(dd))
        if dd[j] < snap_km:
            if j == last:
                continue
            out.append(NODE_XY[j] + rng.normal(0, 0.9, 2)); last = j
        else:
            out.append(p + rng.normal(0, 1.5, 2)); last = -1
    return out

class AP:
    pass

def make_airports(rng):
    aps = {}
    for (name, lat, lon, elev, hdg, pprim, arr_off, dep_off, alt_dep, w, hub) in AIRPORTS:
        a = AP(); a.name = name; a.lat = lat; a.lon = lon; a.elev = float(elev); a.w = w; a.hub = hub
        x, y = to_xy(lon, lat); a.xy = np.array([float(x), float(y)])
        prim = rng.random() < pprim
        a.dir_a = hdg if prim else (hdg + 180) % 360
        # 30 % of airports reverse the runway direction once during the day
        a.switch_t = rng.uniform(9, 18) * 3600 if rng.random() < 0.30 else None
        a.arr_off = arr_off; a.dep_off = dep_off; a.alt_dep = alt_dep
        a.rwy_len = 3.6 if hub else 2.6
        a.gate_phase = rng.uniform(0, 60)
        aps[name] = a
    return aps

def landing_dir(a, t):
    if a.switch_t is not None and t >= a.switch_t:
        return (a.dir_a + 180) % 360
    return a.dir_a

def arrival_proc(a, prev_xy, t_land, rng, hold_laps=0):
    """Waypoints from IAF to rollout end. Returns (W, R, idx_thr, final_len)."""
    h = landing_dir(a, t_land)
    u = hdg_vec(h); nL = np.array([-u[1], u[0]])
    off = a.arr_off[rng.integers(len(a.arr_off))]
    # lateral offsets are defined relative to the primary heading's left normal
    n_prim = np.array([-hdg_vec(a.dir_a)[1], hdg_vec(a.dir_a)[0]])
    thr = a.xy - u * (a.rwy_len / 2.0) + n_prim * off + rng.normal(0, 0.004, 2)
    Lf = rng.uniform(12, 26) if a.hub else rng.uniform(9, 16)
    fap = thr - u * Lf
    R_iaf = 55.0 if a.hub else 40.0
    cands = []
    for base, sign in ((-u, 1), (-u, -1), (u, 1), (u, -1)):
        ang = math.radians(50 if base is not u else 40) * sign
        ca, sa = math.cos(ang), math.sin(ang)
        v = np.array([base[0] * ca - base[1] * sa, base[0] * sa + base[1] * ca])
        cands.append(a.xy + v * R_iaf)
    cands = np.array(cands)
    dd = np.hypot(cands[:, 0] - prev_xy[0], cands[:, 1] - prev_xy[1])
    k = int(np.argmin(dd))
    iaf = cands[k] + rng.normal(0, 1.0, 2)
    side = 1.0 if (iaf - a.xy) @ nL > 0 else -1.0
    W = []; R = []
    c = iaf - prev_xy; cl = np.hypot(*c)
    c = c / cl if cl > 1e-6 else -u
    W.append(iaf); R.append(6.0)
    if hold_laps > 0:
        Rh = 3.2; Lh = rng.uniform(9, 13)
        r = np.array([c[1], -c[0]])  # right of inbound course
        for _ in range(hold_laps):
            W += [iaf + c * Rh, iaf + c * Rh + r * 2 * Rh, iaf - c * (Lh + Rh) + r * 2 * Rh, iaf - c * (Lh + Rh), iaf.copy()]
            R += [Rh, Rh, Rh, Rh, 6.0]
    if k < 2:   # approach side: base leg
        dwb = rng.uniform(4.0, 7.5)
        W.append(fap + side * nL * dwb - u * rng.uniform(0, 3) + rng.normal(0, 0.25, 2)); R.append(2.8)
    else:       # far side: downwind then base
        dw = rng.uniform(7.0, 10.0) if a.hub else rng.uniform(5.0, 7.0)
        W.append(thr + side * nL * dw + u * rng.uniform(2, 9) + rng.normal(0, 0.3, 2)); R.append(3.5)
        W.append(fap + side * nL * dw + rng.normal(0, 0.25, 2)); R.append(2.8)
    W.append(fap + nL * rng.normal(0, 0.03)); R.append(2.8)
    W.append(thr); R.append(0.0)
    idx_thr = len(W) - 1
    W.append(thr + u * rng.uniform(1.4, 2.4)); R.append(0.0)
    return W, R, idx_thr, Lf

def departure_proc(a, dest_xy, t_dep, rng):
    h = landing_dir(a, t_dep)   # departures use the same direction as landings
    pos = None
    if a.alt_dep and landing_dir(a, t_dep) == a.dir_a:
        for (ah, ex, ny, p) in a.alt_dep:
            if rng.random() < p:
                h = ah; pos = a.xy + np.array([ex, ny]); break
    u = hdg_vec(h)
    if pos is None:
        n_prim = np.array([-hdg_vec(a.dir_a)[1], hdg_vec(a.dir_a)[0]])
        off = a.dep_off[rng.integers(len(a.dep_off))]
        pos = a.xy - u * (a.rwy_len / 2.0) + n_prim * off
    start = pos + rng.normal(0, 0.004, 2)
    W = [start, start + u * (a.rwy_len + rng.uniform(3.0, 8.0))]
    R = [0.0, 3.0]
    # departure gates every 60 deg at 45 km
    to = dest_xy - a.xy
    brg = math.degrees(math.atan2(to[0], to[1])) % 360
    g = (round((brg - a.gate_phase) / 60.0) * 60.0 + a.gate_phase) % 360
    W.append(a.xy + hdg_vec(g) * (45.0 if a.hub else 35.0) + rng.normal(0, 1.2, 2)); R.append(6.0)
    return W, R

def cruise_level(D, eastbound, rng):
    if D < 250: fl = rng.uniform(140, 220)
    elif D < 500: fl = rng.uniform(220, 300)
    elif D < 900: fl = rng.uniform(300, 360)
    elif D < 3000: fl = rng.uniform(340, 390)
    else: fl = rng.uniform(330, 410)
    off = 10 if eastbound else 0
    fl = round((fl - off) / 20.0) * 20 + off
    return fl * 100.0

def simulate(P, s_off0, s_off1, cruise_ft, elev0, elev1, arr, t_anchor, anchor, rng, perf):
    """P: dense polyline xy (km). arr: None or dict(s_thr, Lf). anchor: 'start'|'thr'|'mid'.
    Returns arrays at integer seconds (t, x, y, alt_ft, gs_kt, vrate, track, on_ground)."""
    seg = np.hypot(np.diff(P[:, 0]), np.diff(P[:, 1]))
    sp = np.concatenate([[0.0], np.cumsum(seg)])
    S = sp[-1]
    ds = 0.05
    sg = np.arange(0.0, S + ds, ds); sg[-1] = S
    xg = np.interp(sg, sp, P[:, 0]); yg = np.interp(sg, sp, P[:, 1])
    # altitude
    s_from_origin = sg + s_off0
    alt_cl = elev0 + np.interp(s_from_origin / perf, CL_S, CL_A)
    v_dep = np.interp(s_from_origin / perf, CL_S, CL_V)
    if arr is not None:
        d = arr["s_thr"] - sg                       # distance to threshold, negative on rollout
        Lf = arr["Lf"]; lvl = arr["lvl"]; grad = arr["grad"]
        plat = Lf * FT_PER_KM_3DEG
        agl = np.where(d <= 0, 0.0, np.where(d <= Lf, d * FT_PER_KM_3DEG,
                       np.where(d <= Lf + lvl, plat, plat + (d - Lf - lvl) * grad)))
        alt_ds = elev1 + agl
        v_app = np.interp(d, [-2.0, 0.0, 7.0, Lf, Lf + 15.0, Lf + 45.0, Lf + 100.0, Lf + 200.0, Lf + 201.0], [25.0, 135.0, 150.0, 185.0, 220.0, 250.0, 330.0, 470.0, 999.0])
    else:
        d = (S - sg) + s_off1
        alt_ds = elev1 + d * FT_PER_KM_3DEG * 1.0
        v_app = np.full_like(sg, 999.0)
    alt = np.minimum(np.minimum(alt_cl, cruise_ft), alt_ds)
    alt = np.maximum(alt, min(elev0, elev1) if arr is None else np.where(sg < S / 2, elev0, elev1))
    v = np.minimum(np.minimum(np.interp(alt, V_ALT_X, V_ALT_Y) * arr_speed_factor(perf), v_dep), v_app)
    # wind: westerly, grows with altitude
    dxg = np.gradient(xg); dyg = np.gradient(yg)
    nn = np.maximum(np.hypot(dxg, dyg), 1e-12)
    v = v + (alt / 35000.0) * 28.0 * (dxg / nn) * (v > 200)
    v = np.maximum(v, 8.0)
    dt = np.empty_like(sg); dt[0] = 0.0
    dt[1:] = np.diff(sg) / (0.5 * (v[1:] + v[:-1]) * KT)
    tg = np.cumsum(dt)
    if anchor == "start":
        t0 = t_anchor
    elif anchor == "thr":
        t0 = t_anchor - np.interp(arr["s_thr"], sg, tg)
    else:
        t0 = t_anchor - tg[-1] / 2.0
    k0 = math.ceil(t0); k1 = math.floor(t0 + tg[-1])
    k0 = max(k0, 0); k1 = min(k1, 86399)
    if k1 - k0 < 2:
        return None
    tk = np.arange(k0, k1 + 1, dtype=np.float64)
    sk = np.interp(tk - t0, tg, sg)
    x = np.interp(sk, sg, xg); y = np.interp(sk, sg, yg)
    # low-frequency cross-track wander, tapered near both ends
    amp = rng.uniform(0.02, 0.15); wl = rng.uniform(60, 200); ph = rng.uniform(0, 6.28)
    taper = np.clip(np.minimum(sk, S - sk) / 25.0, 0.0, 1.0)
    dx = np.gradient(x); dy = np.gradient(y); nrm = np.maximum(np.hypot(dx, dy), 1e-12)
    wv = amp * np.sin(2 * np.pi * sk / wl + ph) * taper
    x = x + (-dy / nrm) * wv; y = y + (dx / nrm) * wv
    al = np.interp(sk, sg, alt)
    gs = np.interp(sk, sg, v)
    dx = np.gradient(x); dy = np.gradient(y)
    trk = (np.degrees(np.arctan2(dx, dy)) + 360.0) % 360.0
    vr = np.gradient(al) * 60.0
    # on ground: departure roll / rollout
    og = np.zeros(len(tk), dtype=bool)
    if s_off0 == 0.0 and elev0 > -1:
        og |= (sk + 0.0) / perf < CL_S[36]
    if arr is not None:
        og |= sk >= arr["s_thr"]
    return tk, x, y, al, gs, vr, trk, og

def arr_speed_factor(perf):
    return 0.94 + 0.06 * perf

def worker(args):
    wid, flights, outdir, seed = args
    rng = np.random.default_rng([seed, wid, 7])
    aps = make_airports(np.random.default_rng([seed, 1]))
    ext = {e[0]: e for e in EXTERIOR}
    cols = {k: [] for k in ("fkey", "t", "lat", "lon", "alt_ft", "on_ground", "gs_kt", "track_deg", "vrate_fpm")}
    meta = []
    for f in flights:
        fkey, kind, o, dname, tev, hold = f
        perf = rng.uniform(0.85, 1.2)
        try:
            if kind == 0:      # overflight
                e0 = ext[o]; e1 = ext[dname]
                g = gc_box_segment(e0[1], e0[2], e1[1], e1[2])
                if g is None: continue
                stride = max(1, int(round(rng.uniform(95, 130) / g["step"])))
                idx = list(range(0, len(g["x"]), stride))
                if idx[-1] != len(g["x"]) - 1:
                    if len(g["x"]) - 1 - idx[-1] < stride * 0.5 and len(idx) > 1: idx[-1] = len(g["x"]) - 1
                    else: idx.append(len(g["x"]) - 1)
                pts = np.stack([g["x"][idx], g["y"][idx]], axis=1)
                lat_off = rng.normal(0, 1.2, 2)
                mid = snap_nodes(pts[1:-1], rng)
                W = [pts[0] + lat_off] + mid + [pts[-1] + lat_off]
                R = [12.0] * len(W)
                P = fillet_path(np.array(W), np.array(R))
                east = pts[-1][0] > pts[0][0]
                cr = cruise_level(g["D"], east, rng)
                res = simulate(P, g["off0"], g["off1"], cr, 0.0, 0.0, None, tev, "mid", rng, perf)
                orig, dest = o, dname
            elif kind == 2:    # international arrival: exterior -> in-box airport
                e0 = ext[o]; a = aps[dname]
                g = gc_box_segment(e0[1], e0[2], a.lat, a.lon)
                if g is None: continue
                dist_to_ap = np.hypot(g["x"] - a.xy[0], g["y"] - a.xy[1])
                keep = np.nonzero(dist_to_ap >= (80.0 if a.hub else 60.0))[0]
                stride = max(1, int(round(rng.uniform(95, 130) / g["step"])))
                idx = list(keep[::stride]) if len(keep) else []
                pts = np.stack([g["x"][idx], g["y"][idx]], axis=1) if idx else np.zeros((0, 2))
                if len(pts) == 0:
                    pts = np.array([[g["x"][0], g["y"][0]]])
                W = [pts[0] + rng.normal(0, 1.2, 2)] + (snap_nodes(pts[1:], rng) if len(pts) > 1 else [])
                R = [12.0] * len(W)
                Wa, Ra, ithr, Lf = arrival_proc(a, W[-1], tev, rng, hold)
                ithr += len(W)
                W += Wa; R += Ra
                Wn = np.array(W)
                P = fillet_path(Wn, np.array(R))
                # arc length at threshold: project the threshold onto the dense path
                thr = Wn[ithr]
                segl = np.hypot(np.diff(P[:, 0]), np.diff(P[:, 1])); sp = np.concatenate([[0], np.cumsum(segl)])
                j = int(np.argmin(np.hypot(P[:, 0] - thr[0], P[:, 1] - thr[1])))
                arr = dict(s_thr=sp[j], Lf=Lf, lvl=rng.uniform(3, 10), grad=FT_PER_KM_3DEG * rng.uniform(0.9, 1.1))
                east = a.xy[0] > pts[0][0]
                cr = cruise_level(g["D"], east, rng)
                res = simulate(P, g["off0"], 0.0, cr, 0.0, a.elev, arr, tev, "thr", rng, perf)
                orig, dest = o, dname
            elif kind == 1:    # international departure
                a = aps[o]; e1 = ext[dname]
                g = gc_box_segment(a.lat, a.lon, e1[1], e1[2])
                if g is None: continue
                dist_to_ap = np.hypot(g["x"] - a.xy[0], g["y"] - a.xy[1])
                keep = np.nonzero(dist_to_ap >= (80.0 if a.hub else 60.0))[0]
                stride = max(1, int(round(rng.uniform(95, 130) / g["step"])))
                idx = list(keep[::stride]) if len(keep) else []
                if not idx or idx[-1] != len(g["x"]) - 1: idx.append(len(g["x"]) - 1)
                pts = np.stack([g["x"][idx], g["y"][idx]], axis=1)
                Wd, Rd = departure_proc(a, pts[0], tev, rng)
                W = Wd + (snap_nodes(pts[:-1], rng) if len(pts) > 1 else []) + [pts[-1] + rng.normal(0, 1.2, 2)]
                R = Rd + [12.0] * (len(W) - len(Wd))
                P = fillet_path(np.array(W), np.array(R))
                east = pts[-1][0] > a.xy[0]
                cr = cruise_level(g["D"], east, rng)
                res = simulate(P, 0.0, g["off1"], cr, a.elev, 0.0, None, tev, "start", rng, perf)
                orig, dest = o, dname
            else:              # domestic
                a = aps[o]; b = aps[dname]
                D = float(np.hypot(*(b.xy - a.xy)))
                nmid = int(D // 110.0)
                pts = [a.xy + (b.xy - a.xy) * (i + 1) / (nmid + 1) for i in range(nmid)]
                pts = [p for p in pts if np.hypot(*(p - a.xy)) > 75 and np.hypot(*(p - b.xy)) > 80]
                Wd, Rd = departure_proc(a, b.xy, tev, rng)
                mid = snap_nodes(pts, rng) if pts else []
                W = Wd + mid; R = Rd + [12.0] * len(mid)
                Wa, Ra, ithr, Lf = arrival_proc(b, W[-1], tev + D / 0.2, rng, hold)
                ithr += len(W)
                W += Wa; R += Ra
                Wn = np.array(W)
                P = fillet_path(Wn, np.array(R))
                thr = Wn[ithr]
                segl = np.hypot(np.diff(P[:, 0]), np.diff(P[:, 1])); sp = np.concatenate([[0], np.cumsum(segl)])
                j = int(np.argmin(np.hypot(P[:, 0] - thr[0], P[:, 1] - thr[1])))
                arr = dict(s_thr=sp[j], Lf=Lf, lvl=rng.uniform(3, 10), grad=FT_PER_KM_3DEG * rng.uniform(0.9, 1.1))
                cr = cruise_level(D, b.xy[0] > a.xy[0], rng)
                res = simulate(P, 0.0, 0.0, cr, a.elev, b.elev, arr, tev, "start", rng, perf)
                orig, dest = o, dname
        except Exception as ex:  # keep going, count failures
            meta.append((fkey, kind, o, dname, -1.0, hold, f"ERR {type(ex).__name__}: {ex}"))
            continue
        if res is None:
            continue
        tk, x, y, al, gs, vr, trk, og = res
        m = in_box_xy(x, y)
        if m.sum() < 2:
            continue
        # keep only the longest contiguous in-box run (a path can clip a box corner twice)
        ii = np.nonzero(m)[0]
        brk = np.nonzero(np.diff(ii) > 1)[0]
        if len(brk):
            starts = np.concatenate([[0], brk + 1]); ends = np.concatenate([brk, [len(ii) - 1]])
            b = int(np.argmax(ends - starts))
            ii = ii[starts[b]:ends[b] + 1]
        sl = slice(ii[0], ii[-1] + 1)
        n = ii[-1] - ii[0] + 1
        lon, lat = to_ll(x[sl] + rng.normal(0, 0.003, n), y[sl] + rng.normal(0, 0.003, n))
        cols["fkey"].append(np.full(n, fkey, dtype=np.int32))
        cols["t"].append(tk[sl])
        cols["lat"].append(np.round(lat, 6)); cols["lon"].append(np.round(lon, 6))
        cols["alt_ft"].append((np.round(al[sl] / 25.0) * 25.0).astype(np.float32))
        cols["on_ground"].append(og[sl])
        cols["gs_kt"].append(np.round(gs[sl], 1).astype(np.float32))
        cols["track_deg"].append(np.round(trk[sl], 1).astype(np.float32))
        cols["vrate_fpm"].append((np.round(vr[sl] / 64.0) * 64.0).astype(np.float32))
        meta.append((fkey, kind, orig, dest, cr, hold, ""))
    if cols["fkey"]:
        tbl = pa.table({k: pa.array(np.concatenate(v)) for k, v in cols.items()})
        pq.write_table(tbl, os.path.join(outdir, "points", f"part_{wid:04d}.parquet"), compression="zstd", compression_level=1)
        npts = tbl.num_rows
    else:
        npts = 0
    return npts, meta

def diurnal_times(rng, n, flat=0.0):
    """Event times in UTC seconds; local time = UTC+2 (summer)."""
    w_local = np.array([0.3,0.2,0.15,0.15,0.3,1.0,3.5,5.0,5.5,5.5,5.5,5.5,5.5,5.5,5.5,5.5,5.8,6.0,6.0,5.5,5.0,4.0,2.5,0.8])
    w_utc = np.roll(w_local, -2)
    p = w_utc / w_utc.sum()
    p = (1 - flat) * p + flat / 24.0
    hrs = rng.choice(24, size=n, p=p)
    return (hrs + rng.random(n)) * 3600.0

def plan(n_flights, seed):
    rng = np.random.default_rng([seed, 0])
    aps = make_airports(np.random.default_rng([seed, 1]))
    names = [a[0] for a in AIRPORTS]; w = np.array([a[9] for a in AIRPORTS], float); w /= w.sum()
    ext_names = [e[0] for e in EXTERIOR]; ew = np.array([e[3] for e in EXTERIOR], float)
    n_ovf = int(n_flights * 0.43); n_arr = int(n_flights * 0.24); n_dep = int(n_flights * 0.24)
    n_dom = n_flights - n_ovf - n_arr - n_dep
    flights = []
    # overflight pair table
    pairs = []; pw = []
    for i, a in enumerate(EXTERIOR):
        for j, b in enumerate(EXTERIOR):
            if i == j: continue
            D = gc_dist(a[1], a[2], b[1], b[2])
            if D < 350: continue
            g = gc_box_segment(a[1], a[2], b[1], b[2], margin=0.0)
            if g is None or g["chord"] < 80: continue
            pairs.append((a[0], b[0])); pw.append(a[3] * b[3] / (1.0 + D / 1500.0) ** 1.5)
    pw = np.array(pw); pw /= pw.sum()
    sel = rng.choice(len(pairs), size=n_ovf, p=pw)
    tt = diurnal_times(rng, n_ovf, flat=0.15)
    for k, s in enumerate(sel):
        flights.append((0, pairs[s][0], pairs[s][1], float(tt[k]), 0))
    # international arrivals / departures
    def ext_weights(apname):
        a = aps[apname]; ww = np.zeros(len(EXTERIOR))
        for j, e in enumerate(EXTERIOR):
            D = gc_dist(a.lat, a.lon, e[1], e[2])
            if D < 120: continue
            if D > 4500 and apname not in LONG_HAUL_OK: continue
            if D > 2500 and not a.hub: continue
            ww[j] = e[3] / (1.0 + D / 1500.0) ** 1.5
        return ww / ww.sum()
    ewc = {n_: ext_weights(n_) for n_ in names}
    def maybe_hold(apname, t):
        a = aps[apname]
        if a.hub and a.w >= 500 and 5 * 3600 < t < 19 * 3600 and rng.random() < 0.07:
            return int(rng.integers(1, 4))
        return 0
    for kind, n in ((2, n_arr), (1, n_dep)):
        apsel = rng.choice(len(names), size=n, p=w)
        tt = diurnal_times(rng, n)
        for k in range(n):
            apn = names[apsel[k]]
            e = ext_names[rng.choice(len(EXTERIOR), p=ewc[apn])]
            if kind == 2: flights.append((2, e, apn, float(tt[k]), maybe_hold(apn, tt[k])))
            else: flights.append((1, apn, e, float(tt[k]), 0))
    tt = diurnal_times(rng, n_dom)
    k = 0
    while k < n_dom:
        i, j = rng.choice(len(names), size=2, p=w)
        if i == j: continue
        a = aps[names[i]]; b = aps[names[j]]
        if np.hypot(*(a.xy - b.xy)) < 150: continue
        flights.append((3, names[i], names[j], float(tt[k]), maybe_hold(names[j], tt[k]))); k += 1
    order = np.argsort([f[3] for f in flights], kind="stable")
    out = []
    for fkey, i in enumerate(order):
        f = flights[i]
        out.append((fkey, f[0], f[1], f[2], f[3], f[4]))
    return out, aps

def main():
    outdir = sys.argv[1]
    n_flights = int(sys.argv[2]) if len(sys.argv) > 2 else 15000
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 20260918
    os.makedirs(os.path.join(outdir, "points"), exist_ok=True)
    t0 = time.time()
    flights, aps = plan(n_flights, seed)
    t_plan = time.time() - t0
    NW = 20
    # interleave so every worker gets the same mix
    jobs = [(w, flights[w::NW], outdir, seed) for w in range(NW)]
    t1 = time.time()
    with Pool(NW) as pool:
        res = pool.map(worker, jobs)
    t_gen = time.time() - t1
    npts = sum(r[0] for r in res)
    meta = [m for r in res for m in r[1]]
    errs = [m for m in meta if m[6]]
    meta = [m for m in meta if not m[6]]
    rng = np.random.default_rng([seed, 99])
    cat_name = {0: "overflight", 1: "departure", 2: "arrival", 3: "domestic"}
    icaos = set(); rows = []
    for (fkey, kind, o, d, cr, hold, _) in sorted(meta):
        if kind == 0: al = AIRLINES_OVF[rng.integers(len(AIRLINES_OVF))]
        else:
            apn = o if kind in (1, 3) else d
            lst = AIRLINES_BY_AP.get(apn, AIRLINES_GEN)
            al = lst[rng.integers(len(lst))]
        cs = f"{al}{rng.integers(1, 9999)}"
        german = al in ("DLH", "EWG", "CFG", "TUI", "SXS", "BCS")
        while True:
            ic = int(rng.integers(0x3C0000, 0x3FFFFF)) if german else int(rng.integers(0x400000, 0x4CFFFF))
            if ic not in icaos: icaos.add(ic); break
        rows.append((fkey, f"{ic:06x}", cs, kind, cat_name[kind], o, d, cr / 100.0, hold))
    c = list(zip(*rows))
    pq.write_table(pa.table({
        "fkey": pa.array(c[0], pa.int32()), "icao24": pa.array(c[1]), "callsign": pa.array(c[2]),
        "category": pa.array(c[3], pa.uint8()), "category_name": pa.array(c[4]), "origin": pa.array(c[5]),
        "destination": pa.array(c[6]), "cruise_fl": pa.array(c[7], pa.float32()), "hold_laps": pa.array(c[8], pa.int8()),
    }), os.path.join(outdir, "flights_meta.parquet"))
    cfg = {n: {"landing_heading": a.dir_a, "switch_utc_s": a.switch_t} for n, a in aps.items()}
    stats = dict(n_planned=len(flights), n_generated=len(rows), n_errors=len(errs), errors=[e[6] for e in errs[:10]],
                 n_points=npts, plan_s=round(t_plan, 2), generate_s=round(t_gen, 2), seed=seed, workers=NW,
                 airport_config=cfg)
    json.dump(stats, open(os.path.join(outdir, "gen_stats.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in stats.items() if k != "airport_config"}, indent=1))

if __name__ == "__main__":
    main()
