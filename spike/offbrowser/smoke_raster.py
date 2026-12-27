import time, sys, numpy as np
import common as C, raster_core as RC
t=time.perf_counter(); RC.warmup(); print('warmup s', round(time.perf_counter()-t,1))
d = C.decimate(C.load_arrow('synth_r1M_L2_subset'), 14)
s = RC.Store(d); print(s.nv, s.nseg, s.build_paths_s, s.build_segments_s)
for th in (1,4):
    for lw in (0,1.5):
        t=time.perf_counter(); a = s.lines_full(C.COUNTRY, th, lw); print('full', th, lw, round((time.perf_counter()-t)*1000,2), a.dtype, float(a.sum()), int((a>0).sum()))
t=time.perf_counter(); a2,n,k = s.lines_window(C.COUNTRY, *C.s3_window(0.5)); print('win', round((time.perf_counter()-t)*1000,2), n, k, a2.sum())
t=time.perf_counter(); a3,n,k = s.lines_window(C.COUNTRY, *C.s3_window(0.5), C.S4_ALT, C.S4_CATS); print('win4', round((time.perf_counter()-t)*1000,2), n, k, a3.sum())
a = s.lines_full(C.COUNTRY, 4, 0)
idx = RC.to_index(a)
for f in ('png_p1','png_p6','png_rgb1','png_rgb6','webp_lossless','webp_q80','jpeg_q85','raw_idx','zlib1_idx','raw_rgb'):
    t=time.perf_counter(); b = RC.encode(idx, f); print(f, round((time.perf_counter()-t)*1000,2), len(b))
open('shots/raster/smoke/s1.png','wb').write(RC.encode(idx,'png_p6'))
open('shots/raster/smoke/s1_lw.png','wb').write(RC.encode(RC.to_index(s.lines_full(C.COUNTRY, 4, 1.5)).copy(),'png_p6'))
open('shots/raster/smoke/hub.png','wb').write(RC.encode(RC.to_index(s.lines_full(C.HUB, 4, 0)).copy(),'png_p6'))
t=time.perf_counter(); b=RC.shade_eq_hist_png(a); print('eq_hist', round((time.perf_counter()-t)*1000,2), len(b))
