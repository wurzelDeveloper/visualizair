"""Clip Natural Earth GeoJSON layers to a Central Europe box (feature-level bbox test,
no geometry clipping), keep a few properties, round coordinates. Output: basemap/*.geojson"""
import json, sys, os
SRC, OUT = sys.argv[1], sys.argv[2]
BOX = (-6.0, 42.0, 27.0, 60.0)
KEEP = {
 'ne_50m_admin_0_countries': ('countries', ['NAME', 'ISO_A2']),
 'ne_10m_admin_0_boundary_lines_land': ('borders', []),
 'ne_10m_admin_1_states_provinces_lines': ('admin1', []),
 'ne_10m_rivers_lake_centerlines': ('rivers', ['scalerank']),
 'ne_10m_lakes': ('lakes', ['scalerank']),
 'ne_10m_roads': ('roads', ['type', 'scalerank']),
 'ne_10m_populated_places_simple': ('places', ['name', 'scalerank', 'pop_max']),
 'ne_10m_urban_areas': ('urban', []),
}
def walk(c, bb):
    if isinstance(c[0], (int, float)):
        bb[0] = min(bb[0], c[0]); bb[1] = min(bb[1], c[1]); bb[2] = max(bb[2], c[0]); bb[3] = max(bb[3], c[1])
    else:
        for x in c: walk(x, bb)
def rnd(c):
    if isinstance(c[0], (int, float)): return [round(c[0], 4), round(c[1], 4)]
    return [rnd(x) for x in c]
for src, (name, props) in KEEP.items():
    d = json.load(open(os.path.join(SRC, src + '.geojson'), encoding='utf-8'))
    feats = []
    for f in d['features']:
        g = f.get('geometry')
        if not g or not g.get('coordinates'): continue
        bb = [1e9, 1e9, -1e9, -1e9]; walk(g['coordinates'], bb)
        if bb[2] < BOX[0] or bb[0] > BOX[2] or bb[3] < BOX[1] or bb[1] > BOX[3]: continue
        p = f.get('properties') or {}
        feats.append({'type': 'Feature', 'properties': {k: p.get(k) for k in props},
                      'geometry': {'type': g['type'], 'coordinates': rnd(g['coordinates'])}})
    out = os.path.join(OUT, name + '.geojson')
    json.dump({'type': 'FeatureCollection', 'features': feats}, open(out, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
    print(name, len(d['features']), '->', len(feats), 'features,', os.path.getsize(out), 'bytes')
