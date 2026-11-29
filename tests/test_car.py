"""Whole-car integration tests on the emulator (real firmware_v4 ELFs). Slow: minutes.
Run:  .venv/bin/pytest tests -x -v"""


def test_startup_reaches_monitoring(car):
    car.start_car()
    assert car.p.k == {"POS": True, "NEG": True, "LLIM": True, "HLIM": True, "MOTOR_PC": False, "MPPT_PC": False}
    assert car.p.lv_source == "DCDC"
    assert not any(b.traps for b in car.sim.host.boards.values())


def test_drive_forward_and_display_speed(car):
    car.ctl("BRAKE_SENSOR.pressed", True); car.run(0.5)
    car.ctl("DRD.NEXT", True); car.run(0.3); car.ctl("DRD.NEXT", False)
    car.run_until(lambda: car.values()["DRD.drive_state"] == "FORWARD", 2)
    car.ctl("BRAKE_SENSOR.pressed", False)
    car.ctl("PEDAL_SENSOR.pos", 70)
    car.run_until(lambda: car.p.speed * 3.6 > 8, 15)
    car.run(1.5)
    hexd = "".join(car.values()["STR.hex"])
    assert hexd.isdigit() and abs(int(hexd) - car.p.speed * 3.6) <= 3, hexd
    car.ctl("PEDAL_SENSOR.pos", 0)


def test_turn_signal_blinks(car):
    car.ctl("STR.LTS", True)
    seen = set()
    for _ in range(15):
        car.run(0.1)
        seen.add(bool(car.p.lights.get("FL")))
    car.ctl("STR.LTS", False)
    assert seen == {True, False}


def test_next_page_changes_drd_lcd(car):
    before = car.values()["DRD.lcd"]
    car.ctl("STR.NEXT_PAGE", True); car.run(0.3); car.ctl("STR.NEXT_PAGE", False)
    car.run_until(lambda: car.values()["DRD.lcd"] != before, 3)


def test_horn_is_hardware_only(car):
    car.ctl("STR.HORN", True); car.run(0.1)
    assert car.p.horn
    car.cable("SUPP-STR", False); car.run(0.1)
    assert not car.p.horn
    car.cable("SUPP-STR", True); car.ctl("STR.HORN", False); car.run(0.1)


def test_rtd_unplug_sets_mdi_fault(car):
    car.cable("MOTOR-RTD", False)
    car.run_until(lambda: car.p.out("mdi", "RTD_LED"), 12)
    car.cable("MOTOR-RTD", True)


def test_module_overvoltage_trips_pack(car):
    car.ctl("MOD7.dv", 0.45)   # ~4.3 V > 4.2 V limit
    car.run_until(lambda: car.p.hvc_state() == "FAULT", 10)
    assert not car.p.k["POS"] and not car.p.k["NEG"]
    assert car.p.out("mst", "FAULT_OUT")
    # MST reports it in BMSStatus (1 Hz): FaultOverVolt = byte 4 bit 2
    car.run_until(lambda: car.frame(0x200).data[4] & 0x04, 2)
    car.ctl("MOD7.dv", 0)


def test_module_sense_unplug_is_undervoltage(car):
    car.restart()
    car.start_car()
    car.cable("MOD12-TAP", False)        # taps read 0 V
    car.run_until(lambda: car.p.hvc_state() == "FAULT", 10)
    assert car.p.out("mst", "FAULT_OUT")
    car.run_until(lambda: car.frame(0x200).data[4] & 0x08, 2)   # FaultUnderVolt
    car.cable("MOD12-TAP", True)


def test_isospi_break_between_slaveboards(car):
    car.restart()
    car.start_car()
    car.cable("ISOSPI-A-B", False)       # slaveboard A still answers, B doesn't
    car.run_until(lambda: car.p.hvc_state() == "FAULT", 10)
    car.run_until(lambda: car.frame(0x200).data[4] & 0x01, 2)   # ErrCommFail
    car.cable("ISOSPI-A-B", True)


def test_estop_from_fresh_start(car):
    car.restart()
    car.start_car()
    car.ctl("DRIVER_ESTOP.pressed", True)
    car.run_until(lambda: car.p.hvc_state() == "FAULT", 3)
    assert car.p.out("hvc", "ESTOP_LED")
    car.ctl("DRIVER_ESTOP.pressed", False)


def test_tel_unplug_faults_hvc_on_heartbeat_timeout(car):
    car.restart()
    car.start_car()
    car.cable("DIST-TEL", False)          # TEL loses power and its CAN link
    t0 = car.sim.host.time_ms
    car.run_until(lambda: car.p.hvc_state() == "FAULT", 6)
    assert not car.p.powered["tel"]
    assert car.sim.host.time_ms - t0 >= 2500  # HVC allows 3 s without TEL's heartbeat
    # HvcFault 0x321 byte 2: bit 4 = TEL heartbeat timeout
    car.run_until(lambda: car.frame(0x321).data[2] & 0x10, 1)
    car.cable("DIST-TEL", True)


def test_mc_fault_flashes_drd_motor_fault(car):
    car.restart()
    car.start_car()
    car.ctl("MOTOR_CONTROLLER.fault", "OverCurrentError")
    seen = set()
    for _ in range(20):
        car.run(0.1)
        seen.add(bool(car.p.out("drd", "FLT_MCU")))
    car.ctl("MOTOR_CONTROLLER.fault", "none")
    assert seen == {True, False}   # DRD flashes FLT_MCU 200 ms on / off


def test_motor_overtemp_reported_by_mdi(car):
    car.ctl("MOTOR.temp_offset", 90)          # ~120 degC winding
    car.run_until(lambda: car.frame(0x501) and car.frame(0x501).data[0] & 0x04, 4)
    car.ctl("MOTOR.temp_offset", 0)


def test_ptt_from_str_reaches_drd(car):
    car.ctl("STR.PTT", True)
    car.run_until(lambda: car.p.out("drd", "PTT_EN"), 1)
    car.ctl("STR.PTT", False)
    car.run_until(lambda: not car.p.out("drd", "PTT_EN"), 1)


def test_efuse_trip_faults_dist(car):
    car.ctl("DIST.FUSE_TRIP_DRD", True); car.run(0.2); car.ctl("DIST.FUSE_TRIP_DRD", False)
    car.run_until(lambda: car.values()["DIST.state"] == "FAULT", 2)
    car.run(0.3)
    assert not car.p.powered["drd"] and not car.p.powered["mdi"]   # DIST cuts every rail in FAULT


def test_mppt_chain_and_mst_unplug(car):
    car.restart()
    car.start_car()
    car.run_until(lambda: all(car.p.mppt_powered(u) for u in "ABCD"), 5)
    car.cable("MPPT-B-C", False)          # C and D lose 12 V + CAN; A and B keep running
    car.run(0.5)
    assert car.p.mppt_powered("A") and car.p.mppt_powered("B")
    assert not car.p.mppt_powered("C") and not car.p.mppt_powered("D")
    car.cable("MPPT-B-C", True)
    car.cable("MST-HVC", False)           # MST is a daughterboard on HVC: power, FAULT, CAN all go
    car.run_until(lambda: car.p.hvc_state() == "FAULT", 10)
    assert not car.p.powered["mst"]
    car.cable("MST-HVC", True)


def test_restart_unplugged_then_build_the_bench(car):
    car.sim.commands.put({"cmd": "sim", "action": "restart", "unplugged": True})
    car.run(0.1)
    assert not any(car.p.cables.values())
    car.ctl("STARTUP_SWITCH.pos", "ON")
    car.run(1)
    assert not any(car.p.powered.values())        # the startup wire runs through DIST, the trunk and JCT
    for cid in list(car.p.cables):
        car.cable(cid, True)
    car.run_until(lambda: car.p.hvc_state() == "MONITORING", 75)
