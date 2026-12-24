import json
import time
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from app import api, config
from app.auth import get_db, sign

TOKEN = "123456:TEST"


def init_data(user_id, token=TOKEN, age=0):
    data = {"auth_date": str(int(time.time()) - age), "user": json.dumps({"id": user_id})}
    return urlencode(data | {"hash": sign(data, token)})


@pytest.fixture
def client(sessions, monkeypatch):
    monkeypatch.setattr(config, "BOT_TOKEN", TOKEN)
    monkeypatch.setattr(config, "ADMIN_IDS", {1})

    def override():
        with sessions() as db:
            yield db

    api.app.dependency_overrides[get_db] = override
    api._hits.clear()
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


def headers(user_id, **kwargs):
    return {"X-Init-Data": init_data(user_id, **kwargs)}


@pytest.mark.parametrize("head,code", [
    ({}, 401), (headers(1, token="999:FAKE"), 401), (headers(1, age=90000), 401), (headers(42), 403)])
def test_unauthorized(client, head, code):
    assert client.get("/api/patients", headers=head).status_code == code


def test_doctor_sees_only_own(client, doctor, patient):
    assert client.get("/api/me", headers=headers(500)).json()["role"] == "doctor"
    assert client.get("/api/patients", headers=headers(500)).json()["items"] == []
    body = {"name": "Yangi Bemor", "phone": "901234500"}
    assert client.post("/api/patients", json=body, headers=headers(500)).status_code == 403
    assert client.get("/api/audit", headers=headers(500)).status_code == 403


def test_admin_flow(client, doctor, patient, slot):
    admin = headers(1)
    body = {"doctor_id": doctor.id, "patient_id": patient.id, "start_at": slot.isoformat()}
    assert client.post("/api/appointments", json=body, headers=admin).status_code == 200
    again = client.post("/api/appointments", json=body, headers=admin)
    assert again.status_code == 400 and again.json()["detail"] == "Bu vaqt band"
    day = slot.date().isoformat()
    assert len(client.get(f"/api/appointments?day={day}", headers=admin).json()) == 1
    report = client.get(f"/api/reports?start={day}&end={day}", headers=admin).json()
    assert report["by_status"] == {"booked": 1}


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(api, "LIMIT", 2)
    codes = [client.get("/api/me", headers=headers(1)).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def link(db, patient, telegram_id):
    patient.telegram_id = telegram_id
    db.commit()


def test_guest_sees_only_public_doctors(client, doctor):
    guest = headers(42)
    assert client.get("/api/me", headers=guest).json()["role"] == "guest"
    rows = client.get("/api/doctors", headers=guest).json()
    assert [r["name"] for r in rows] == ["Ali Valiyev"]
    assert "telegram_id" not in rows[0] and "active" not in rows[0]
    for path in ("/api/my/appointments", "/api/patients", "/api/audit", f"/api/slots?doctor_id={doctor.id}&day=2030-01-07"):
        assert client.get(path, headers=guest).status_code == 403


def test_patient_flow(client, db, doctor, patient, slot):
    link(db, patient, 900)
    me_ = headers(900)
    assert client.get("/api/me", headers=me_).json()["role"] == "patient"
    assert client.get("/api/patients", headers=me_).status_code == 403
    assert client.get("/api/reports?start=2030-01-01&end=2030-01-02", headers=me_).status_code == 403
    day = slot.date().isoformat()
    assert "10:00" in client.get(f"/api/slots?doctor_id={doctor.id}&day={day}", headers=me_).json()

    body = {"doctor_id": doctor.id, "patient_id": patient.id, "start_at": slot.isoformat()}
    made = client.post("/api/my/appointments", json=body, headers=me_)
    assert made.status_code == 200
    assert client.post("/api/my/appointments", json=body, headers=me_).json()["detail"] == "Bu vaqt band"

    mine = client.get("/api/my/appointments", headers=me_).json()
    assert len(mine) == 1 and mine[0]["upcoming"] and mine[0]["doctor"] == "Ali Valiyev"

    appointment_id = made.json()["id"]
    assert client.put(f"/api/my/appointments/{appointment_id}/cancel", headers=me_).status_code == 200
    assert client.get("/api/my/appointments", headers=me_).json()[0]["status"] == "cancelled"
    # xodimlar yo'llari yopiq
    assert client.put(f"/api/appointments/{appointment_id}/status", json={"status": "done"}, headers=me_).status_code == 403


def test_patient_cannot_touch_others(client, db, doctor, patient, slot):
    from app import services
    other = services.save_patient(db, 1, {"name": "Boshqa Odam", "phone": "935550011"})
    link(db, patient, 900)
    link(db, other, 901)
    item = services.book(db, 1, doctor.id, other.id, slot)
    mine = headers(900)
    assert client.get("/api/my/appointments", headers=mine).json() == []
    assert client.put(f"/api/my/appointments/{item.id}/cancel", headers=mine).status_code == 403
    body = {"doctor_id": doctor.id, "patient_id": other.id, "start_at": slot.replace(hour=11).isoformat()}
    assert client.post("/api/my/appointments", json=body, headers=mine).status_code == 403


def test_patient_active_limit(client, db, doctor, patient, slot):
    link(db, patient, 900)
    me_ = headers(900)
    for hour in (10, 11, 12, 13):
        body = {"doctor_id": doctor.id, "patient_id": patient.id, "start_at": slot.replace(hour=hour).isoformat()}
        result = client.post("/api/my/appointments", json=body, headers=me_)
        assert result.status_code == (200 if hour < 13 else 400)
    assert "3 tadan" in result.json()["detail"]


def test_dashboard_and_patient_move(client, sessions, doctor, patient, slot):
    from app import services
    with sessions() as db:
        p = db.get(type(patient), patient.id)
        p.telegram_id = 77
        db.commit()
        item = services.book(db, 1, doctor.id, patient.id, slot)
        aid = item.id
    h = {"X-Init-Data": init_data(77)}
    new = slot.replace(hour=11)
    r = client.put(f"/api/my/appointments/{aid}/move", json={"start_at": new.isoformat()}, headers=h)
    assert r.status_code == 200
    assert client.get("/api/my/appointments", headers=h).json()[0]["start_at"].startswith(new.isoformat()[:13])
    # boshqa foydalanuvchi ko'chira olmaydi, bemor dashboardni ko'ra olmaydi
    assert client.put(f"/api/my/appointments/{aid}/move", json={"start_at": slot.isoformat()},
                      headers={"X-Init-Data": init_data(78)}).status_code == 403
    assert client.get("/api/dashboard", headers=h).status_code == 403
    d = client.get("/api/dashboard", headers={"X-Init-Data": init_data(1)}).json()
    assert set(d) == {"today", "yesterday"} and d["today"]["booked"] == 0
    docs = client.get("/api/doctors", headers=h).json()
    assert docs[0]["next_free"] and "telegram_id" not in docs[0]

def contact_data(user_id, phone="+998947582407"):
    data = {"auth_date": str(int(time.time())),
            "contact": json.dumps({"user_id": user_id, "phone_number": phone})}
    return urlencode(data | {"hash": sign(data, TOKEN)})


def test_register_in_app(client):
    body = {"name": "Test Bemor", "consent": True, "contact": contact_data(55)}
    assert client.post("/api/register", json=body | {"consent": False}, headers=headers(55)).status_code == 400
    # boshqa odamning raqami va soxta imzo rad etiladi
    assert client.post("/api/register", json=body, headers=headers(56)).status_code == 400
    forged = body | {"contact": body["contact"] + "0"}
    assert client.post("/api/register", json=forged, headers=headers(55)).status_code == 400
    assert client.post("/api/register", json=body, headers=headers(55)).status_code == 200
    assert client.get("/api/me", headers=headers(55)).json()["role"] == "patient"


def test_register_links_existing_patient(client, patient):
    body = {"name": "Boshqa Ism", "consent": True, "contact": contact_data(57, patient.phone)}
    assert client.post("/api/register", json=body, headers=headers(57)).status_code == 200
    assert client.get("/api/me", headers=headers(57)).json()["patients"][0]["id"] == patient.id

def test_admin_deletes_unused_doctor(client, doctor):
    url = f"/api/doctors/{doctor.id}"
    assert client.delete(url, headers=headers(55)).status_code == 403
    assert client.delete(url, headers=headers(config.ADMIN_IDS and next(iter(config.ADMIN_IDS)))).json() == {"deleted": True}