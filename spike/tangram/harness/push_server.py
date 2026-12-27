"""Stock recorded-data path A: a Python process runs the tangram Runtime and pushes one table with
tangram_explore.Session.push(ScatterLayer(table)). usage: push_server.py CONFIG.toml FILE.parquet [label]
Prints 'PUSHED <seconds> <parquet bytes>' and then serves until SIGINT/SIGTERM."""
import asyncio, signal, sys, time
import pyarrow.parquet as pq
import tangram_core
from tangram_explore import ScatterLayer, Session


async def main() -> None:
    cfg, path = sys.argv[1], sys.argv[2]
    label = sys.argv[3] if len(sys.argv) > 3 else "pushed"
    tb = pq.read_table(path, columns=["longitude", "latitude", "altitude", "timestamp", "flight_id"])
    async with tangram_core.Runtime(cfg) as runtime:
        session = Session(runtime.state)
        print("READY", flush=True)
        if "--wait-signal" in sys.argv:   # push when the harness sends SIGUSR1 (page already open)
            ev = asyncio.Event()
            asyncio.get_running_loop().add_signal_handler(signal.SIGUSR1, ev.set)
            await ev.wait()
        t0 = time.time()
        try:
            layer = await session.push(ScatterLayer(tb, label=label))
            st = runtime.state.explore_state
            print("PUSHED", round(time.time() - t0, 3), len(st.data[layer.id]), tb.num_rows, flush=True)
        except Exception as e:  # e.g. Redis unreachable
            print("PUSH_FAILED", type(e).__name__, str(e)[:300], flush=True)
        await runtime.wait()


asyncio.run(main())
