import pytest

from audit.config import Settings


@pytest.fixture
def settings() -> Settings:
    return Settings(
        session_secret="test-secret",
        public_base_url="http://testserver",
        site_base_url="http://site.test",
        notify_email="notify@example.test",
        admin_token="admin-test",
        jobs_token="jobs-test",
    )
