# Walk tar headers of the remote split archive with HTTP range requests (no payload download).
import sys, subprocess, json
T="v2026.09.18-planes-readsb-prod-0"
PART=2_000_000_000
def fetch(off, n):
    part = off // PART
    name = ["aa","ab","ac"][part]
    lo = off - part*PART
    assert lo + n <= PART
    url=f"https://github.com/adsblol/globe_history_2026/releases/download/{T}/{T}.tar.{name}"
    out = subprocess.run(["curl","-s","-L","-A","curl","-m","60","-r",f"{lo}-{lo+n-1}",url],capture_output=True).stdout
    assert len(out)==n, (len(out), off)
    return out
off=int(sys.argv[1]) if len(sys.argv)>1 else 0
maxhops=int(sys.argv[2]) if len(sys.argv)>2 else 80
for i in range(maxhops):
    h=fetch(off,512)
    if h==b"\0"*512: print("EOF at",off); break
    name=h[:100].rstrip(b"\0").decode()
    prefix=h[345:500].rstrip(b"\0").decode()
    size=int(h[124:136].rstrip(b"\0 ").decode() or "0",8)
    typ=chr(h[156])
    print(off, typ, size, prefix+name, flush=True)
    off += 512 + ((size+511)//512)*512
