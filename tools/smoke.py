"""Boot every board with all its device models, run a few seconds, print what each did."""
import collections, sys, time
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from emulator import renode_host as rh, config

secs = float(sys.argv[1]) if len(sys.argv) > 1 else 3
h = rh.Host()
boards = {}
for name in config.BOARDS:
    elf = config.FIRMWARE_DIR / f"firmware/components/{name}/build/{config.BUILD_TYPE}/{name}.elf"
    boards[name] = h.add_board(name, config.ROOT / f"emulator/renode/boards/{name}.resc", elf)
h.finish_setup()
tx = collections.defaultdict(collections.Counter)
for b in boards.values():
    b.on_can_tx(lambda f: tx[f.src].update([f.can_id]))
    # simple full bus: deliver every frame to every other powered board
    if not __import__("os").environ.get("NOROUTE"): b.on_can_tx(lambda f: [o.can_deliver(f) for o in boards.values() if o.name != f.src])
for b in boards.values():
    b.power_on()
# idle-high inputs
boards["dist"].gpio_set("C", 0, True)
for p in (12, 13, 14, 15): boards["dist"].gpio_set("B", p, True)
t = time.time()
steps = int(secs * 1000 / config.STEP_MS)
for i in range(steps):
    h.step(config.STEP_MS)
wall = time.time() - t
print(f"{secs}s virtual in {wall:.1f}s wall ({secs/wall:.2f}x real time)")
for n, b in boards.items():
    print(f"{n:5s} pc={b.symbol_at_pc():32s} tx=" + " ".join(f"{k:x}:{v}" for k, v in sorted(tx[n].items())))
m = boards["mdi"]; print("MDI dacs", m.peripheral("i2c2.dac_accel").Code, m.peripheral("i2c1.dac_regen").Code, "rtd cfg", hex(m.peripheral("spi1.rtd").Config))
d = boards["drd"]; lcd = d.peripheral("spi1.lcd"); print("DRD lcd on", lcd.DisplayOn, "data bytes", lcd.DataBytes)
s = boards["str"]; hx = s.peripheral("i2c1.hex"); print("STR hex digits", hx.Digit(0), hx.Digit(1), "shutdown", hx.Shutdown)
c = boards["mst"].peripheral("spi2.chain"); print("MST chain cmds", c.Commands, hex(c.LastCommand))
a = boards["hvc"].peripheral("adc1"); print("HVC adc conv", a.Conversions, "scan", a.ScanMode, "dma", a.DmaMode, "ext", a.ExternalTrigger, a.ExtSel, "len", a.SequenceLength)
import collections as _c
for n in ("mst", "drd", "mdi", "tel", "hvc"):
    hist = _c.Counter()
    for i in range(30):
        h.step(3); hist[boards[n].symbol_at_pc()] += 1
    print(n, hist.most_common(5))
print({n: round(b.time_ms) for n, b in boards.items()})
for n, b in boards.items():
    if b.traps: print("TRAP", n, b.traps[:3])
