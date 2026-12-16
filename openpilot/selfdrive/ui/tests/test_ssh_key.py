"""Exercise the production fetcher without starting the graphics/event loop."""
import ast
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock  # noqa: TID251 - stdlib doubles for isolated production-code pytest tests

import pytest
import requests


def fetcher_class():
  path = Path(__file__).resolve().parents[1] / 'widgets/ssh_key.py'
  node = next(n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ClassDef) and n.name == 'SshKeyFetcher')
  scope = {'Params': object, 'Callable': Callable, 'requests': requests, 'tr': lambda text: text}
  exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), scope)
  return scope['SshKeyFetcher']


class MemoryParams:
  def __init__(self):
    self.data = {'GithubUsername': 'previous', 'GithubSshKeys': 'ssh-ed25519 previous-test-key'}

  def put(self, key, value):
    self.data[key] = value

  def remove(self, key):
    self.data.pop(key, None)


@pytest.mark.parametrize('failure', ['timeout', '404', 'empty'])
def test_fetch_failure_preserves_keys(monkeypatch, failure):
  params = MemoryParams()
  before = dict(params.data)
  fetcher = fetcher_class()(params)
  callback = Mock()
  fetcher._on_response = callback
  response = SimpleNamespace(text='   ', raise_for_status=Mock())
  if failure == '404':
    response.raise_for_status.side_effect = requests.HTTPError('404')
  get = Mock(return_value=response, side_effect=requests.Timeout() if failure == 'timeout' else None)
  monkeypatch.setattr(requests, 'get', get)
  fetcher._fetch_thread('replacement')
  fetcher.update()
  fetcher.update()
  assert params.data == before
  callback.assert_called_once()
  assert callback.call_args.args[0]
  get.assert_called_once_with('https://github.com/replacement.keys', timeout=15)


def test_success_replaces_keys_and_explicit_clear_still_removes(monkeypatch):
  params = MemoryParams()
  fetcher = fetcher_class()(params)
  callback = Mock()
  fetcher._on_response = callback
  monkeypatch.setattr(requests, 'get', Mock(return_value=SimpleNamespace(text=' new-test-key\n', raise_for_status=Mock())))
  fetcher._fetch_thread('replacement')
  fetcher.update()
  assert params.data == {'GithubUsername': 'replacement', 'GithubSshKeys': 'new-test-key'}
  callback.assert_called_once_with(None)
  fetcher.clear()
  assert params.data == {}


def test_mici_error_callback_displays_preserved_username():
  path = Path(__file__).resolve().parents[1] / 'mici/layouts/settings/developer.py'
  tree = ast.parse(path.read_text())
  node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'on_response')
  button = Mock()
  params = SimpleNamespace(get=lambda key: 'previous')
  gui = Mock()
  scope = {'self': SimpleNamespace(_ssh_keys_btn=button), 'username': 'replacement',
           'ui_state': SimpleNamespace(params=params), 'gui_app': gui, 'BigDialog': Mock()}
  exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), scope)
  scope['on_response']('network failure')
  button.set_value.assert_called_once_with('previous')
  button.set_enabled.assert_called_once_with(True)
