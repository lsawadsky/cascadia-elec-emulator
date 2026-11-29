"""Wall-clock cost of each board alone: python tools/perf.py [mips] [boards...]"""
import sys, time
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from emulator import renode_host as rh, config
mips = int(sys.argv[1]) if len(sys.argv) > 1 else config.DEFAULT_MIPS
names = sys.argv[2:] or config.BOARDS
for name in names:
    h = rh.Host()
    b = h.add_board(name, config.ROOT / f"emulator/renode/boards/{name}.resc",
                    config.FIRMWARE_DIR / f"firmware/components/{name}/build/Debug/{name}.elf", mips)
    h.finish_setup(); b.power_on()
    if name == "dist":
        b.gpio_set("C", 0, True)
    h.step(500)
    t = time.time()
    for i in range(200): h.step(10)
    print(f"{name:5s} @{mips} MIPS: {2/(time.time()-t):.2f}x real time", flush=True)
