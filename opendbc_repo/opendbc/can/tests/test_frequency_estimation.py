"""Production CANParser/Packer regression for auto-learned message periods."""
import pytest
from opendbc.can import CANParser, CANPacker, native
from opendbc.can.tests import TEST_DBC


def parse_times(times, frequency=0):
  parser = CANParser(TEST_DBC, [('CAN_FD_MESSAGE', frequency)], 0)
  packer = CANPacker(TEST_DBC)
  for seconds in times:
    parser.update([int(seconds * 1e9), [packer.make_can_msg('CAN_FD_MESSAGE', 0, {})]])
  return parser, parser.message_states[245]


@pytest.mark.parametrize('period', [0.5, 1., 2.])
def test_frequency_counts_intervals_not_samples(period):
  _, state = parse_times([1., 1. + period, 1. + 2 * period, 1. + 3 * period])
  assert state.frequency == pytest.approx(1. / period)
  assert state.timeout_threshold == pytest.approx(period * 10e9)


def test_nonuniform_intervals():
  _, state = parse_times([1., 1.7, 3.1])
  assert state.frequency == pytest.approx(2. / 2.1)
  assert state.timeout_threshold == pytest.approx(10.5e9)


@pytest.mark.parametrize('times', [[1.], [1., 3.], [1., 1.5, 2.], [1., 1., 1.]])
def test_learning_waits_for_sample_and_elapsed_threshold(times):
  _, state = parse_times(times)
  assert state.frequency == 0


def test_explicit_frequency_is_not_relearned():
  _, state = parse_times([1., 3., 5.], frequency=20)
  assert state.frequency == 20
  assert state.timeout_threshold == 0.5e9


def test_slow_message_timeout_boundary():
  _, state = parse_times([1., 3., 5.])
  assert state.valid(25_000_000_000, False)
  assert not state.valid(25_000_000_001, False)


def test_native_dispatch_matches_python_when_available(monkeypatch):
  if native.raw_values is None:
    pytest.skip('compiled CAN native decoder not available; Python path tested separately')
  _, compiled = parse_times([1., 2., 3.])
  monkeypatch.setattr(native, 'raw_values', None)
  _, python = parse_times([1., 2., 3.])
  assert compiled.vals == python.vals
  assert compiled.frequency == python.frequency
  assert compiled.timeout_threshold == python.timeout_threshold


def test_full_500_sample_deque_learns_within_one_second_and_caps_at_100hz():
  parser, state = parse_times([1. + i / 1000 for i in range(499)])
  assert len(state.timestamps) == 499
  assert state.frequency == 0
  packer = CANPacker(TEST_DBC)
  packer.counters[245] = state.counter + 1
  parser.update([1_499_000_000, [packer.make_can_msg('CAN_FD_MESSAGE', 0, {})]])
  assert len(state.timestamps) == state.timestamps.maxlen == 500
  assert state.frequency == 100
  assert state.timeout_threshold == 100_000_000


def test_parser_timeout_boundary_and_invalid_count(monkeypatch):
  from opendbc.can.parser import CAN_INVALID_CNT
  monkeypatch.setattr('opendbc.can.parser.time.monotonic_ns', lambda: 1_000_000_000)
  parser, state = parse_times([1., 3., 5.])
  assert parser.can_valid
  parser.update([25_000_000_000, []])
  assert parser.bus_timeout
  assert parser.can_valid
  assert parser.can_invalid_cnt == 0
  for count in range(1, CAN_INVALID_CNT + 1):
    parser.update([25_000_000_000 + count, []])
    assert parser.can_valid == (count < CAN_INVALID_CNT)
    assert parser.can_invalid_cnt == count
  assert not state.valid(parser._last_update_nanos, parser.bus_timeout)
