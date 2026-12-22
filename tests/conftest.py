from datetime import datetime, time, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from app import config, services
from app.db import Base, make_engine


@pytest.fixture
def sessions(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/test.db")
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def db(sessions):
    with sessions() as session:
        yield session


@pytest.fixture
def doctor(db):
    return services.save_doctor(db, 1, dict(name="Ali Valiyev", specialty="Terapevt", telegram_id=500,
                                            work_start="09:00", work_end="17:00", slot_minutes=30,
                                            work_days="0123456", active=True))


@pytest.fixture
def patient(db):
    return services.save_patient(db, 1, {"name": "Vali Aliyev", "phone": "90 123 45 67"})


@pytest.fixture
def slot():
    """Ertadan keyingi kun, soat 10:00."""
    return datetime.combine(config.now().date() + timedelta(days=2), time(10))