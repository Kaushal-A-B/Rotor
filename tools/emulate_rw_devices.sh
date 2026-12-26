#!/bin/sh
# The chip as a device the host writes to as well as reads (programs/i2c_regfile_slave.pws), against six recordings of real hosts and real devices
# (a 24AA025UID EEPROM three times, a DS1307 clock, an AD5258 potentiometer, an MCP23017 I/O expander). Each prints PASS or FAIL; the script stops at the first FAIL.
#   emulate_rw_devices.sh PATH/TO/emul/replay        (the RTL or the netlist build of tools/gl_fast/emul.cpp)
set -eu
cd "$(dirname "$0")/.."
B="--bin $1"; R=realdata/i2c; E="python3 tools/emulate_real.py"
EE=$R/eeprom_24xx/microchip_24aa025uid/24aa025uid
$E ${EE}_seqrndread8_pagewrite8_seqrndread8.sr --rw --addr 0x50 --pagemask 15 --fill 0xFF $B
$E ${EE}_seqrndread16_pagewrite16_seqrndread16.sr --rw --addr 0x50 --pagemask 15 --fill 0xFF $B
$E ${EE}_seqrndread32_pagewrite16crosspageboundary_seqrndread32.sr --rw --addr 0x50 --pagemask 15 --fill 0xFF $B
$E $R/rtc_dallas_ds1307/rtc_ds1307_200khz.sr --rw --addr 0x68 --pagemask 0x3f --memmask 0x3f $B
$E $R/potentiometer/analog_devices_ad5258/ad5258_write_63_read_100bytes_restart.sr --rw --addr 0x1a --incr 0 $B
$E $R/microchip_mcp23017/mcp23017_counter_init_ab_write_read.sr --rw --addr 0x20 --alias 0x12,2,2 $B
