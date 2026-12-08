"""Fail-fast coverage for required backend secrets and database URLs."""

import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.core.config import Settings, _load_settings, settings


REQUIRED_SECRET_SETTINGS = ("DATABASE_URL", "SYNC_DATABASE_URL", "JWT_SECRET_KEY")


class SettingsSecurityTests(unittest.TestCase):
    def test_supabase_is_default_and_uses_existing_urls(self):
        urls = {
            "DATABASE_URL": "postgresql+asyncpg://u:p@cloud/db",
            "SYNC_DATABASE_URL": "postgresql://u:p@cloud/db",
        }
        with patch.dict(os.environ, clear=True):
            configured = Settings(_env_file=None, JWT_SECRET_KEY="test", **urls)
        self.assertEqual(configured.DATABASE_MODE, "supabase")
        self.assertEqual(configured.DATABASE_URL, urls["DATABASE_URL"])
        self.assertEqual(configured.SYNC_DATABASE_URL, urls["SYNC_DATABASE_URL"])

    def test_local_mode_uses_only_local_url_for_both_drivers(self):
        with patch.dict(os.environ, {
            "DATABASE_URL": "postgresql+asyncpg://u:p@cloud/db",
            "SYNC_DATABASE_URL": "",
        }, clear=True):
            configured = Settings(
                _env_file=None,
                DATABASE_MODE="local",
                LOCAL_DATABASE_URL="postgresql://u:p%40ss@127.0.0.1:55432/techzone_hrm",
                JWT_SECRET_KEY="test",
            )
        self.assertEqual(configured.DATABASE_URL, "postgresql+asyncpg://u:p%40ss@127.0.0.1:55432/techzone_hrm")
        self.assertEqual(configured.SYNC_DATABASE_URL, "postgresql://u:p%40ss@127.0.0.1:55432/techzone_hrm")

    def test_invalid_local_url_fails_without_falling_back_to_cloud(self):
        for url in ("", "sqlite:///local.db", "postgresql://u:secret-manager-marker@localhost:broken/db"):
            with self.subTest(url=url), patch.dict(os.environ, {
                "DATABASE_MODE": "local",
                "LOCAL_DATABASE_URL": url,
                "DATABASE_URL": "postgresql+asyncpg://u:p@cloud/db",
                "SYNC_DATABASE_URL": "postgresql://u:p@cloud/db",
                "JWT_SECRET_KEY": "test",
            }, clear=True):
                with self.assertRaises(RuntimeError) as caught:
                    _load_settings(env_file=None)
                self.assertIn("LOCAL_DATABASE_URL", str(caught.exception))
                self.assertNotIn("secret-manager-marker", str(caught.exception))

    def test_blank_database_and_jwt_settings_are_rejected(self):
        with patch.dict(os.environ, clear=True), self.assertRaises(ValidationError):
            Settings(
                _env_file=None,
                DATABASE_URL="",
                SYNC_DATABASE_URL="",
                JWT_SECRET_KEY="",
            )

    def test_startup_error_names_missing_settings_without_echoing_values(self):
        blank = {name: "" for name in REQUIRED_SECRET_SETTINGS}
        with patch.dict(os.environ, blank, clear=True):
            with self.assertRaises(RuntimeError) as caught:
                _load_settings(env_file=None)

        message = str(caught.exception)
        for name in REQUIRED_SECRET_SETTINGS:
            self.assertIn(name, message)
        self.assertNotIn("password=", message.lower())
        self.assertNotIn("secret-manager-marker", message)

    def test_current_configuration_keeps_ot_policy_disabled(self):
        self.assertEqual(settings.OT_REGISTRATION_POLICY_MODE, "DISABLED")


if __name__ == "__main__":
    unittest.main()
