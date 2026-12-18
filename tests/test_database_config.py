import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import data_loader_sql as sql


class DatabaseConfigTests(unittest.TestCase):
    def test_environment_takes_priority(self):
        with patch.dict(os.environ, DATABASE_URL='sqlite://'):
            self.assertEqual(sql.get_database_url(), 'sqlite://')

    def test_local_config_is_optional_until_sql_is_requested(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, clear=True), \
                patch.object(sql, '__file__', str(Path(directory) / 'data_loader_sql.py')):
            with self.assertRaisesRegex(RuntimeError, 'DATABASE_URL'):
                sql.get_database_url()
            config = Path(directory) / '.streamlit' / 'secrets.toml'
            config.parent.mkdir()
            config.write_text('DATABASE_URL = "sqlite://"')
            self.assertEqual(sql.get_database_url(), 'sqlite://')
