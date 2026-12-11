# Vacuum Gauge readout -
# Device: Inficon BPG 400
# Author: Cody Roberson
# Date: 20261207

from dataclasses import dataclass
import time
from typing import List, Optional

import serial


_PRESSURE_UNITS = {
    0: ("mbar", 12.5),
    1: ("Torr", 12.625),
    2: ("Pa", 10.5),
}
_PASCALS_PER_UNIT = {
    "mbar": 100.0,
    "Torr": 133.32236842105263,
    "Pa": 1.0,
}
_EMISSION_MODES = {
    0: "off",
    1: "25 µA",
    2: "5 mA",
    3: "degas",
}
_ERRORS = {
    0x5: "Pirani adjusted poorly",
    0x8: "BA error",
    0x9: "Pirani error",
}


@dataclass(frozen=True)
class GaugeReading:
    pressure: Optional[float]
    unit: str
    emission: str
    adjustment_enabled: bool
    toggle_bit: bool
    error_code: int
    error: str
    software_version: float
    sensor_type: int
    raw_frame: bytes


def parse_frame(frame: bytes) -> GaugeReading:
    """Decode one complete nine-byte BPG400 transmit frame."""
    if len(frame) != 9:
        raise ValueError("A BPG400 transmit frame must contain exactly 9 bytes")
    if frame[0] != 7 or frame[1] != 5:
        raise ValueError("Invalid BPG400 frame length or page number")
    if frame[8] != sum(frame[1:8]) & 0xFF:
        raise ValueError("Invalid BPG400 frame checksum")

    status = frame[2]
    unit_code = (status >> 4) & 0x03
    unit_info = _PRESSURE_UNITS.get(unit_code)
    if unit_info is None:
        unit, pressure = "unknown", None
    else:
        unit, exponent_offset = unit_info
        measurement = (frame[4] << 8) | frame[5]
        pressure = 10 ** (measurement / 4000 - exponent_offset)

    error_code = frame[3] >> 4
    if error_code == 0:
        error = "No error"
    else:
        error = _ERRORS.get(error_code, f"Unknown error (0x{frame[3]:02X})")

    return GaugeReading(
        pressure=pressure,
        unit=unit,
        emission=_EMISSION_MODES[status & 0x03],
        adjustment_enabled=bool(status & 0x04),
        toggle_bit=bool(status & 0x08),
        error_code=error_code,
        error=error,
        software_version=frame[6] / 20,
        sensor_type=frame[7],
        raw_frame=bytes(frame),
    )


class BPG400FrameParser:
    """Synchronize and decode the continuous stream of BPG400 transmit frames."""

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, data: bytes) -> List[GaugeReading]:
        self._buffer.extend(data)
        readings = []

        while len(self._buffer) >= 2:
            start = self._buffer.find(b"\x07\x05")
            if start == -1:
                keep_last_byte = self._buffer[-1:] == b"\x07"
                self._buffer[:] = self._buffer[-1:] if keep_last_byte else b""
                break
            if start:
                del self._buffer[:start]
            if len(self._buffer) < 9:
                break

            frame = bytes(self._buffer[:9])
            try:
                reading = parse_frame(frame)
            except ValueError:
                del self._buffer[0]
                continue

            readings.append(reading)
            del self._buffer[:9]

        return readings


class VacuumGauge:
    def __init__(self, port):
        self.port = port
        self.ser = serial.Serial(
            port,
            baudrate=9600,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.1,
            xonxoff=False,
            rtscts=False,
            dsrdtr=False,
        )
        self._parser = BPG400FrameParser()

    def read_measurement(self, timeout: float = 2.0) -> GaugeReading:
        """Return the newest complete queued frame, or time out if none arrives."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            readings = self._parser.feed(self.ser.read(max(1, self.ser.in_waiting)))
            if readings:
                return readings[-1]
        raise TimeoutError("Timed out waiting for a BPG400 transmit frame")

    def read_pressure(self, unit: Optional[str] = None) -> Optional[float]:
        """Read pressure in the selected gauge unit, or convert to mbar, Torr, or Pa."""
        reading = self.read_measurement()
        if unit is None or reading.pressure is None:
            return reading.pressure
        if unit not in _PASCALS_PER_UNIT:
            raise ValueError("unit must be 'mbar', 'Torr', or 'Pa'")
        pressure_in_pascals = reading.pressure * _PASCALS_PER_UNIT[reading.unit]
        return pressure_in_pascals / _PASCALS_PER_UNIT[unit]


if __name__ == "__main__":
    V = VacuumGauge("/dev/cu.usbserial-A7022UKB")
    pressure = V.read_pressure(unit="Torr")
    print(f"{pressure} Torr")

