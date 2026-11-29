"""Tests for atomic production configuration loading and saving."""

import json

import pytest

from libs.config_store import ConfigStore


def test_save_and_load_config(tmp_path):
    path = tmp_path / 'nested' / 'config.json'
    expected = {
        'mcu_history': ['STM32F427II', 'STM32F103C8'],
        'last_interface': 'JTAG',
        'data_series': [{'name': 'Temperature', 'pattern': 'temp=<N>'}],
    }

    ConfigStore(path).save(expected)

    assert ConfigStore(path).load() == expected
    assert not path.with_suffix('.json.tmp').exists()


def test_backward_compatibility_with_old_config(tmp_path):
    path = tmp_path / 'config.json'
    old_config = ['STM32F427II', 'STM32F103C8']
    path.write_text(json.dumps(old_config), encoding='utf-8')

    assert ConfigStore(path).load() == {
        'mcu_history': old_config,
        'last_interface': 'SWD',
        'data_series': [],
    }


def test_config_with_empty_history(tmp_path):
    path = tmp_path / 'config.json'
    config = {'mcu_history': [], 'last_interface': 'SWD'}
    path.write_text(json.dumps(config), encoding='utf-8')
    assert ConfigStore(path).load() == {**config, 'data_series': []}


def test_config_file_does_not_exist(tmp_path):
    assert ConfigStore(tmp_path / 'missing.json').load() == ConfigStore.defaults()


def test_invalid_json_config_raises_actionable_error(tmp_path):
    path = tmp_path / 'config.json'
    path.write_text('{invalid json content', encoding='utf-8')
    with pytest.raises(json.JSONDecodeError):
        ConfigStore(path).load()


@pytest.mark.parametrize('config, message', [
    ({'last_interface': 'USB'}, 'last_interface'),
    ({'mcu_history': 'STM32'}, 'mcu_history'),
    ({'data_series': [{'name': 'Temperature'}]}, 'data series'),
])
def test_invalid_schema_is_rejected(tmp_path, config, message):
    path = tmp_path / 'config.json'
    path.write_text(json.dumps(config), encoding='utf-8')
    with pytest.raises(ValueError, match=message):
        ConfigStore(path).load()
