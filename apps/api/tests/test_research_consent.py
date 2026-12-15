"""Research participation consent: off by default, enforced by the server, separate from checking."""

from uuid import uuid4

import pytest
import sqlalchemy as sa

from test_api import consent, research_consent, signal_payload


def stored_counts(client, participant_id):
    from app.database.connection import get_db
    from app.database.models import LiveSignal, SignalEvent

    db = next(client.app.dependency_overrides[get_db]())
    try:
        return (
            db.query(LiveSignal).filter_by(participant_id=participant_id).count(),
            db.query(SignalEvent).filter_by(participant_id=participant_id).count(),
        )
    finally:
        db.close()


def event(participant_id):
    return {"participant_id": str(participant_id), "event_type": "signal_shown", "platform": "claude"}


@pytest.fixture
def enrolled(client, auth_headers):
    participant_id = uuid4()
    headers = auth_headers(participant_id)
    assert consent(client, participant_id, headers).status_code == 200
    return participant_id, headers


def test_research_consent_is_off_by_default(client, enrolled):
    participant_id, headers = enrolled
    body = client.get(f"/v1/research-consent/{participant_id}", headers=headers).json()
    assert body["status"] == "not_granted"
    assert body["consent_version"] is None and body["updated_at"] is None


def test_without_research_consent_checking_works_and_nothing_is_kept(client, enrolled):
    participant_id, headers = enrolled
    # Even a client that claims research=true is not stored without the server-side consent.
    for research in (False, True):
        response = client.post("/v1/signal", json=signal_payload(participant_id, research=research), headers=headers)
        assert response.status_code == 200
        assert response.json()["status"] == "signal"
    assert client.post("/v1/events", json=event(participant_id), headers=headers).status_code == 403
    assert stored_counts(client, participant_id) == (0, 0)


def test_opting_in_keeps_results_only_when_the_extension_also_says_so(client, enrolled):
    participant_id, headers = enrolled
    granted = research_consent(client, participant_id, headers)
    assert granted.status_code == 200
    assert granted.json()["status"] == "granted" and granted.json()["consent_version"] == "research-test"
    assert client.get(f"/v1/research-consent/{participant_id}", headers=headers).json()["status"] == "granted"

    client.post("/v1/signal", json=signal_payload(participant_id, answer_hash="b" * 64), headers=headers)
    assert stored_counts(client, participant_id) == (0, 0), "research=false on the request: not kept"
    client.post("/v1/signal", json=signal_payload(participant_id, research=True), headers=headers)
    assert client.post("/v1/events", json=event(participant_id), headers=headers).status_code == 200
    assert stored_counts(client, participant_id) == (1, 1)


def test_withdrawing_stops_collection_and_can_delete_what_was_kept(client, enrolled):
    participant_id, headers = enrolled
    research_consent(client, participant_id, headers)
    client.post("/v1/signal", json=signal_payload(participant_id, research=True), headers=headers)
    client.post("/v1/events", json=event(participant_id), headers=headers)
    assert stored_counts(client, participant_id) == (1, 1)

    withdrawn = research_consent(client, participant_id, headers, status="withdrawn")
    assert withdrawn.json()["status"] == "withdrawn" and withdrawn.json()["deleted_records"] == 0
    client.post("/v1/signal", json=signal_payload(participant_id, answer_hash="c" * 64, research=True), headers=headers)
    assert client.post("/v1/events", json=event(participant_id), headers=headers).status_code == 403
    assert stored_counts(client, participant_id) == (1, 1), "nothing new after withdrawal; old records kept"

    deleted = research_consent(client, participant_id, headers, status="withdrawn", delete_collected=True)
    assert deleted.json()["deleted_records"] == 2
    assert stored_counts(client, participant_id) == (0, 0)
    # Checking still works after withdrawal.
    after = client.post("/v1/signal", json=signal_payload(participant_id, answer_hash="d" * 64), headers=headers)
    assert after.status_code == 200


def test_research_consent_belongs_to_the_authenticated_participant(client, enrolled, auth_headers):
    participant_id, _ = enrolled
    other_headers = auth_headers(uuid4())
    assert research_consent(client, participant_id, other_headers).status_code == 403
    assert client.get(f"/v1/research-consent/{participant_id}", headers=other_headers).status_code == 403


def test_an_unavailable_result_is_never_replayed_so_retry_can_succeed(client, enrolled, monkeypatch):
    from app.api.routes import signal as signal_route
    from app.schemas.signal import SignalResponse
    from app.services.signal_service import MockSignalProvider

    participant_id, headers = enrolled
    research_consent(client, participant_id, headers)

    class Down:
        def evaluate(self, request):
            return SignalResponse(
                confidence=None, assessmentState="unavailable", score=None,
                explanation="down", modelVersion="test", processingLatencyMs=0,
            )

    monkeypatch.setattr(signal_route, "get_provider", lambda: Down())
    first = client.post("/v1/signal", json=signal_payload(participant_id, research=True), headers=headers)
    assert first.json()["assessmentState"] == "unavailable"

    monkeypatch.setattr(signal_route, "get_provider", lambda: MockSignalProvider())
    retry = client.post("/v1/signal", json=signal_payload(participant_id, research=True), headers=headers)
    assert retry.json()["modelVersion"] == "mock-v1"
    assert stored_counts(client, participant_id) == (1, 0), "the failed record is replaced, not duplicated"

    from app.database.connection import get_db
    from app.database.models import LiveSignal

    db = next(client.app.dependency_overrides[get_db]())
    try:
        assert db.query(LiveSignal).filter_by(participant_id=participant_id).one().model_version == "mock-v1"
    finally:
        db.close()


def test_study_enrollment_records_research_consent(client, monkeypatch):
    from pydantic import SecretStr

    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "study_enrollment_code", SecretStr("study-code-123456"))
    enrolled = client.post(
        "/v1/study/enroll",
        json={"enrollment_code": "study-code-123456", "consent_version": "test-consent", "consent": True},
    )
    assert enrolled.status_code == 201
    body = enrolled.json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    status = client.get(f"/v1/research-consent/{body['participant_id']}", headers=headers).json()
    assert status["status"] == "granted" and status["consent_version"] == "test-consent"
    assert client.post("/v1/events", json=event(body["participant_id"]), headers=headers).status_code == 200


def test_migration_0003_backfills_only_study_participants(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings
    from test_migrations import API_DIR

    url = f"sqlite:///{(tmp_path / 'research.db').as_posix()}"
    monkeypatch.setattr(get_settings(), "database_url", url)
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(API_DIR / "alembic"))
    engine = sa.create_engine(url)
    try:
        command.upgrade(config, "0002_study_trials")
        rows = {
            "11111111111141118111111111111111": ("granted", "A"),
            "22222222222242228222222222222222": ("granted", "default"),
            "33333333333343338333333333333333": ("withdrawn", "C"),
        }
        with engine.begin() as connection:
            for participant_id, (status, condition) in rows.items():
                connection.execute(
                    sa.text(
                        "INSERT INTO participants (id, consent_status, consent_version, condition) "
                        "VALUES (:id, :status, 'v1', :condition)"
                    ),
                    {"id": participant_id, "status": status, "condition": condition},
                )
        command.upgrade(config, "head")
        with engine.connect() as connection:
            result = dict(
                connection.execute(sa.text("SELECT id, research_consent_status FROM participants")).all()
            )
        assert result == {
            "11111111111141118111111111111111": "granted",
            "22222222222242228222222222222222": "not_granted",
            "33333333333343338333333333333333": "not_granted",
        }
        command.downgrade(config, "0002_study_trials")
        columns = {column["name"] for column in sa.inspect(engine).get_columns("participants")}
        assert "research_consent_status" not in columns
    finally:
        engine.dispose()
