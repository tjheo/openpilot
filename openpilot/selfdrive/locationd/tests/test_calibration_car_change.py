"""Use actual CarParams serialization with the production startup reset helper."""
import ast
from pathlib import Path
from unittest.mock import Mock  # noqa: TID251 - stdlib doubles for isolated production-code pytest tests

import capnp
import pytest
from openpilot.cereal import car


def reset_function():
  path = Path(__file__).resolve().parents[1] / 'calibrationd.py'
  tree = ast.parse(path.read_text())
  node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'reset_calibration_on_car_change')
  scope = {'car': car, 'capnp': capnp, 'cloudlog': Mock()}
  exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), scope)
  return scope['reset_calibration_on_car_change']


def cp(fingerprint, brand):
  return car.CarParams.new_message(carFingerprint=fingerprint, brand=brand)


@pytest.mark.parametrize('old_fp,new_fp,old_brand,new_brand,reset', [
  ('car-a', 'car-a', 'hyundai', 'hyundai', False),
  ('car-a', 'car-b', 'hyundai', 'hyundai', True),
  ('car-a', 'car-b', 'mock', 'hyundai', False),
  ('car-a', 'car-b', 'hyundai', 'mock', False),
  ('', 'car-b', '', 'hyundai', False),
  ('car-a', '', 'hyundai', '', False),
  ('car-a', 'car-b', '', 'hyundai', False),
])
def test_vehicle_identity_reset(old_fp, new_fp, old_brand, new_brand, reset):
  params = Mock()
  params.get.return_value = cp(old_fp, old_brand).to_bytes()
  reset_function()(params, cp(new_fp, new_brand))
  params.get.assert_called_once_with('CarParamsPrevRoute')
  if reset:
    params.remove.assert_called_once_with('CalibrationParams')
  else:
    params.remove.assert_not_called()


@pytest.mark.parametrize('previous', [None, b'', b'bad', b'\xff' * 8])
def test_missing_or_malformed_previous_preserves_calibration(previous):
  params = Mock()
  params.get.return_value = previous
  reset_function()(params, cp('car-a', 'hyundai'))
  params.remove.assert_not_called()


def test_reset_runs_before_calibrator_construction():
  path = Path(__file__).resolve().parents[1] / 'calibrationd.py'
  tree = ast.parse(path.read_text())
  main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
  calls = [n for n in ast.walk(main) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
  reset = next(n for n in calls if n.func.id == 'reset_calibration_on_car_change')
  calibrator = next(n for n in calls if n.func.id == 'Calibrator')
  assert reset.lineno < calibrator.lineno


def test_startup_actually_resets_before_calibrator_reads_params():
  path = Path(__file__).resolve().parents[1] / 'calibrationd.py'
  tree = ast.parse(path.read_text())
  helper = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'reset_calibration_on_car_change')
  main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
  data = {'CarParamsPrevRoute': cp('car-a', 'hyundai').to_bytes(),
          'CarParams': cp('car-b', 'hyundai').to_bytes(), 'CalibrationParams': b'old calibration'}
  params = Mock()
  params.get.side_effect = lambda key, **kwargs: data.get(key)
  params.remove.side_effect = lambda key: data.pop(key)
  class StartupComplete(Exception):
    pass
  def calibrator(**kwargs):
    assert 'CalibrationParams' not in data
    raise StartupComplete
  messaging = Mock()
  messaging.log_from_bytes.return_value = cp('car-b', 'hyundai')
  scope = {'car': car, 'capnp': capnp, 'cloudlog': Mock(), 'NoReturn': object,
           'Params': lambda: params, 'Calibrator': calibrator,
           'config_realtime_process': Mock(), 'messaging': messaging}
  exec(compile(ast.Module(body=[helper, main], type_ignores=[]), str(path), 'exec'), scope)
  with pytest.raises(StartupComplete):
    scope['main']()
  assert params.get.call_args_list[0].args == ('CarParams',)
  assert params.get.call_args_list[0].kwargs == {'block': True}
  messaging.log_from_bytes.assert_called_once_with(data['CarParams'], car.CarParams)


@pytest.mark.parametrize('final_fingerprint', ['car-a', 'car-b'])
def test_mock_intermediate_route_keeps_existing_calibration(final_fingerprint):
  # Characterize existing policy, not a guarantee of remount detection with yaw trim.
  data = {'CalibrationParams': b'existing calibrated state'}
  params = Mock()
  params.get.side_effect = data.get
  params.remove.side_effect = data.pop
  route_a = cp('car-a', 'hyundai')
  route_mock = cp('mock', 'mock')
  data['CarParamsPrevRoute'] = route_a.to_bytes()
  reset_function()(params, route_mock)
  data['CarParamsPrevRoute'] = route_mock.to_bytes()
  reset_function()(params, cp(final_fingerprint, 'hyundai'))
  params.remove.assert_not_called()
  assert data['CalibrationParams'] == b'existing calibrated state'
