# Renode problems found (and worked around)

With the pinned build firmware_v4's SIL uses (`renode-1.16.1+20260623git3f5a91013`) and its
`stm32f103rct6.repl`. Several of these also affect **firmware_v4/sim** tests; worth porting.

| Problem | Symptom | Workaround here |
|---|---|---|
| `STM32F1AFIO` forwards only **port A** pins to the EXTI, ignoring `AFIO_EXTICRx`. | Interrupt inputs on PB/PC/PD never fire (STR PTT PB10, cruise PB13; DIST eFuse faults PB12–15; DRD BRK_IN PC9; HVC ESTOP PC4 ...). Polled inputs still work, which hides it. | `Board.gpio_set` feeds the EXTI line itself when EXTICR selects that port (`renode_host.py`). |
| `STM32G0DMA` (the F103 repl's DMA) uses G0 DMAMUX-style request routing. | HVC's ADC scan + circular DMA never transfers. | `ElecDMA.cs`: an STM32F1 DMA (requests = 1-based channel numbers, burst mem→periph). |
| Global quantum longer than the SysTick period loses ticks when >1 machine runs. | With 5 ms quanta STR sent a third of its 100 ms frames. | Quantum 1 ms (`config.QUANTUM_S`). |
| Default quantum is tiny; sync dominates. | 2.5× slower. | 1 ms quantum. |
| `machine Reset` zeroes VTOR and there's no flash alias at 0x0. | After reset PC = 0, CPU halts. | `Board._boot` sets VTOR = 0x08000000 and loads SP/PC from flash. |
| Monitor variables are machine-scoped. | `$elf` set while another machine was current: every board loaded STR's ELF. | `mach clear` before setting `$elf`. |
| `STM32F1_I2C` never completes a polled HAL transfer; peripherals only implementing 32-bit access ignore HAL's byte/half-word accesses (SPI DR, DMA PSIZE=16). | HAL_MAX_DELAY hangs; SPI and ADC-DMA silently dead. | C# I2C/SPI/ADC models implementing byte/word/dword access. |
| `CANMessageFrame` delivered straight into another machine's controller from a CPU thread races its execution. | Intermittent HVC CAN TX-queue overflow → `Error_Handler`. | `CanRouter.Deliver`: receiver time-domain events (direct only from the host thread between steps). |
| `cpu SkipTime` from a CPU hook hangs the emulation. | — | Not used (idle-loop acceleration abandoned). |
| `include file.cs` compiles each file as its own assembly. | Models in different files can't reference each other. | Host merges `emulator/renode/cs/*.cs` into one file. |
