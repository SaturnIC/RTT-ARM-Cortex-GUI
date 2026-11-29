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

    def load(self):
        try:
            with open(self.path, 'r', encoding='utf-8') as config_file:
                data = json.load(config_file)
        except FileNotFoundError:
            return self.defaults()

        if isinstance(data, dict):
            return data
        if isinstance(data, list):
            # Compatibility with the original history-only format.
            return {'mcu_history': data, 'last_interface': 'SWD', 'data_series': []}
        raise ValueError(f'Unsupported configuration format in {self.path}')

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
