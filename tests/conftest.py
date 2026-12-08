import pytest

from audit.config import Settings


@pytest.fixture
def settings() -> Settings:
    return Settings(
        session_secret="test-secret-0123456789abcdefghijklmn",
        public_base_url="http://testserver",
        notify_email="notify@example.test",
        admin_token="admin-test-token-0123456789abcdefghij",
        jobs_token="jobs-test-token-0123456789abcdefghijk",
    )
