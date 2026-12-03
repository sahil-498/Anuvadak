"""Test-only startup isolation for every generated-project Django subprocess."""
import pytest

from scripts.generated_project_test_support import isolated_generated_project_environment


@pytest.fixture(scope="session", autouse=True)
def generated_project_test_environment():
    with isolated_generated_project_environment():
        yield
