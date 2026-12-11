import unittest
from unittest.mock import patch

from vacuumgauge import VacuumGauge


def frame(measurement):
    data = bytearray([7, 5, 0x10, 0, measurement >> 8, measurement & 0xFF, 20, 1])
    data.append(sum(data[1:]) & 0xFF)
    return bytes(data)


class FakeSerial:
    def __init__(self, data):
        self.data = bytearray(data)

    @property
    def in_waiting(self):
        return len(self.data)

    def read(self, size):
        result = bytes(self.data[:size])
        del self.data[:size]
        return result


class VacuumGaugeTests(unittest.TestCase):
    def test_returns_newest_complete_frame_and_keeps_partial_frame(self):
        first, second, third = frame(1000), frame(2000), frame(3000)
        serial_port = FakeSerial(first + second + third[:4])
        with patch("vacuumgauge.serial.Serial", return_value=serial_port):
            gauge = VacuumGauge("test")

        self.assertEqual(gauge.read_measurement().raw_frame, second)
        serial_port.data.extend(third[4:])
        self.assertEqual(gauge.read_measurement().raw_frame, third)

    def test_skips_corrupt_frame_and_returns_latest_valid_frame(self):
        corrupt = bytearray(frame(2000))
        corrupt[-1] ^= 1
        latest = frame(3000)
        serial_port = FakeSerial(frame(1000) + corrupt + latest)
        with patch("vacuumgauge.serial.Serial", return_value=serial_port):
            gauge = VacuumGauge("test")
        self.assertEqual(gauge.read_measurement().raw_frame, latest)

    def test_incomplete_frame_times_out_and_can_finish_later(self):
        complete = frame(3000)
        serial_port = FakeSerial(complete[:4])
        with patch("vacuumgauge.serial.Serial", return_value=serial_port):
            gauge = VacuumGauge("test")
        with self.assertRaises(TimeoutError):
            gauge.read_measurement(timeout=0.001)
        serial_port.data.extend(complete[4:])
        self.assertEqual(gauge.read_measurement().raw_frame, complete)


if __name__ == "__main__":
    unittest.main()
