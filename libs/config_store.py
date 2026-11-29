"""Persistent application configuration without GUI import side effects."""

import json
import os
from pathlib import Path


class ConfigStore:
    def __init__(self, path):
        self.path = Path(path)

    @staticmethod
    def defaults():
        return {'mcu_history': [], 'last_interface': 'SWD', 'data_series': []}

    @staticmethod
    def _validate(data):
        config = ConfigStore.defaults()
        if not isinstance(data, dict):
            raise ValueError('Configuration must be a JSON object')

        history = data.get('mcu_history', [])
        if (not isinstance(history, list)
                or not all(isinstance(mcu, str) for mcu in history)):
            raise ValueError('mcu_history must be a list of MCU names')
        config['mcu_history'] = history[:10]

        interface = data.get('last_interface', 'SWD')
        if interface not in ('SWD', 'JTAG'):
            raise ValueError('last_interface must be SWD or JTAG')
        config['last_interface'] = interface

        series = data.get('data_series', [])
        if not isinstance(series, list):
            raise ValueError('data_series must be a list')
        for item in series:
            if (not isinstance(item, dict)
                    or not isinstance(item.get('name'), str)
                    or not isinstance(item.get('pattern'), str)
                    or not item['name']
                    or not item['pattern']):
                raise ValueError('Each data series needs a nonempty name and pattern')
        config['data_series'] = series
        return config

    def load(self):
        try:
            with open(self.path, 'r', encoding='utf-8') as config_file:
                data = json.load(config_file)
        except FileNotFoundError:
            return self.defaults()

        if isinstance(data, list):
            # Compatibility with the original history-only format.
            data = {'mcu_history': data}
        return self._validate(data)

    def save(self, config):
        """Write via a sibling temporary file so readers never see partial JSON."""
        temporary_path = self.path.with_suffix(self.path.suffix + '.tmp')
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(temporary_path, 'w', encoding='utf-8') as config_file:
                json.dump(config, config_file, indent=2)
                config_file.flush()
                os.fsync(config_file.fileno())
            os.replace(temporary_path, self.path)
        except Exception:
            try:
                temporary_path.unlink()
            except OSError:
                pass
            raise
