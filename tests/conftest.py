import pytest

from wordle_club.store import Store


@pytest.fixture
def store():
    db = Store(":memory:")
    yield db
    db.close()
