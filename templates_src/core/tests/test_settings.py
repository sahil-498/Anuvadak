"""Database URLs retain encoded credentials and deployment options."""
from django.test import SimpleTestCase
from config.settings import _parse_database_url


class DatabaseSettingsTests(SimpleTestCase):
    def test_postgres_url_decodes_credentials_and_ssl(self):
        config = _parse_database_url("postgresql://user%40app:p%3Aa%2Fss@[::1]:5433/db%20name?sslmode=require")
        self.assertEqual(config["USER"], "user@app")
        self.assertEqual(config["PASSWORD"], "p:a/ss")
        self.assertEqual(config["HOST"], "::1")
        self.assertEqual(config["PORT"], 5433)
        self.assertEqual(config["NAME"], "db name")
        self.assertEqual(config["OPTIONS"], {"sslmode": "require"})

    def test_unsupported_scheme_does_not_expose_password(self):
        with self.assertRaises(ValueError) as error:
            _parse_database_url("mysql://user:secret-password@host/database")
        self.assertNotIn("secret-password", str(error.exception))
