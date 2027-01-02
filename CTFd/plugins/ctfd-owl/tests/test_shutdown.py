import datetime

import pytest
from CTFd.models import Users, db
from CTFd.utils.security.auth import generate_user_token

from conftest import DBUtils, add_host, hosts, models, owl, runtime


@pytest.fixture
def api(app, entities, monkeypatch):
    monkeypatch.setattr(owl.ControlUtil, "frequency_limit", lambda: False)
    token = generate_user_token(
        Users.query.get(entities.users[0]), expiration=hosts.utcnow() + datetime.timedelta(days=1),
    ).value
    return app.test_client(), {"Authorization": f"Token {token}", "Content-Type": "application/json"}


def retry_host(host_id):
    host = models.OwlHosts.query.get(host_id)
    host.retry_at = None
    db.session.commit()
    runtime.reconcile_host(host_id)


@pytest.mark.parametrize("failure", ["fail_frp", "fail_remove"])
def test_shutdown_remains_visible_until_both_cleanup_stages_complete(app, entities, fake_runtime, api, failure):
    host_id = add_host()
    key = runtime.create_instance(entities.users[0], entities.challenge, "personal", [(entities.challenge, 1)])
    runtime.reconcile_host(host_id)
    client, headers = api
    path = f"/plugins/ctfd-owl/container?challenge_id={entities.challenge}"
    response = client.delete(path, json={}, headers=headers)
    assert response.status_code == 202 and response.json["status"] == "stopping"
    services = client.get(path, headers=headers).json["containers_data"]
    assert models.OwlServiceContainers.query.filter_by(instance_id=key).count() > 1
    assert services == [{"status": "stopping", "remaining_time": 0, "cleanup_delayed": False}]
    assert client.post(path, json={}, headers=headers).status_code == 409
    with pytest.raises(ValueError, match="already exists"):
        runtime.create_instance(entities.users[0], entities.challenge, "personal", [(entities.challenge, 1)])
    assert DBUtils.get_current_containers_for_challenge(entities.users[0], entities.challenge) is None

    setattr(fake_runtime, failure, True)
    runtime.reconcile_host(host_id)
    rows = models.OwlContainers.query.filter_by(instance_id=key).all()
    for row in rows:
        row.start_time = hosts.utcnow() - datetime.timedelta(days=2)
    db.session.commit()
    services = client.get(path, headers=headers).json["containers_data"]
    assert services == [{"status": "stopping", "remaining_time": 0, "cleanup_delayed": True}]
    physical_services = models.OwlServiceContainers.query.filter_by(instance_id=key).all()
    if failure == "fail_frp":
        assert all(service.docker_status == "missing" for service in physical_services)
        assert any(service.proxy_status == "unknown" for service in physical_services)
    else:
        assert all(service.docker_status == "unknown" for service in physical_services)
        assert all(service.proxy_status in ("removed", "disabled") for service in physical_services)
    menu = client.get("/plugins/ctfd-owl/instances", headers=headers).json["instances"]
    assert len(menu) == 1 and menu[0]["status"] == "stopping"
    assert menu[0]["services"] == services
    assert models.OwlServiceContainers.query.filter_by(instance_id=key, removed=False).count() > 0

    setattr(fake_runtime, failure, False)
    retry_host(host_id)
    assert models.OwlInstances.query.get(key).status == "stopped"
    assert "containers_data" not in client.get(path, headers=headers).json
    assert client.get("/plugins/ctfd-owl/instances", headers=headers).json["instances"] == []
    assert models.OwlServiceContainers.query.filter_by(instance_id=key, removed=False).count() == 0


def test_stop_during_proxy_reconciliation_does_not_report_premature_removal(app, entities, fake_runtime, api):
    host_id = add_host()
    key = runtime.create_instance(entities.users[0], entities.challenge, "personal", [(entities.challenge, 1)])
    runtime.reconcile_host(host_id)
    fake_runtime.after_proxy = lambda: runtime.stop_instances(instance_ids=[key])
    runtime.reconcile_host(host_id)
    assert fake_runtime.proxies[host_id]
    client, headers = api
    path = f"/plugins/ctfd-owl/container?challenge_id={entities.challenge}"
    services = client.get(path, headers=headers).json["containers_data"]
    assert services == [{"status": "stopping", "remaining_time": 0, "cleanup_delayed": False}]
    physical_services = models.OwlServiceContainers.query.filter_by(instance_id=key).all()
    assert all(service.proxy_status == "removing" for service in physical_services if service.port)
    runtime.reconcile_host(host_id)
    assert fake_runtime.proxies[host_id] == set()
    assert models.OwlInstances.query.get(key).status == "stopped"
    assert "containers_data" not in client.get(path, headers=headers).json


def test_shutdown_visibility_respects_personal_ownership(app, entities, fake_runtime, api):
    host_id = add_host()
    key = runtime.create_instance(entities.users[1], entities.challenge, "personal", [(entities.challenge, 1)])
    runtime.reconcile_host(host_id)
    runtime.stop_instances(instance_ids=[key])
    client, headers = api
    response = client.get(
        f"/plugins/ctfd-owl/container?challenge_id={entities.challenge}&owner_user_id={entities.users[1]}",
        headers=headers,
    )
    assert "containers_data" not in response.json
    assert client.get("/plugins/ctfd-owl/instances", headers=headers).json["instances"] == []


def test_multitask_shutdown_is_one_summary_without_service_details(app, entities, fake_runtime, api):
    host_id = add_host()
    linked = models.DynamicCheckChallenge(
        name="Linked", category="web", value=100, type="dynamic_check_docker", dirname="tasks/sanity-task",
    )
    db.session.add(linked)
    db.session.commit()
    key = runtime.create_instance(
        entities.users[0], entities.challenge, "personal", [(entities.challenge, 1), (linked.id, 2)],
    )
    runtime.reconcile_host(host_id)
    runtime.stop_instances(instance_ids=[key])
    client, headers = api
    menu = client.get("/plugins/ctfd-owl/instances", headers=headers).json["instances"]
    assert len(menu) == 1
    assert models.OwlServiceContainers.query.filter_by(instance_id=key).count() > 1
    expected = [{"status": "stopping", "remaining_time": 0, "cleanup_delayed": False}]
    assert menu[0]["services"] == expected
    for challenge_id in (entities.challenge, linked.id):
        response = client.get(f"/plugins/ctfd-owl/container?challenge_id={challenge_id}", headers=headers)
        assert response.json["containers_data"] == expected


def test_shared_disconnect_and_actual_shutdown_have_distinct_progress(app, entities, fake_runtime, api):
    host_id = add_host()
    challenge = models.DynamicCheckChallenge.query.get(entities.challenge)
    challenge.type = owl.SharedDynamicCheckValueChallenge.id
    db.session.commit()
    key = runtime.create_instance(None, entities.challenge, "shared", [(entities.challenge, 1)])
    runtime.reconcile_host(host_id)
    DBUtils.touch_shared_session(entities.users[0], entities.challenge)
    client, headers = api
    path = f"/plugins/ctfd-owl/container?challenge_id={entities.challenge}"
    response = client.delete(path, json={}, headers=headers)
    assert response.status_code == 200 and response.json["success"]
    assert models.OwlInstances.query.get(key).desired_state == "running"
    assert client.get(path, headers=headers).json["warm_available"]
    assert client.get("/plugins/ctfd-owl/instances", headers=headers).json["instances"] == []

    DBUtils.touch_shared_session(entities.users[0], entities.challenge)
    runtime.stop_instances(instance_ids=[key])
    assert client.get(path, headers=headers).json["containers_data"][0]["status"] == "stopping"
    assert client.post(path, json={}, headers=headers).status_code == 409
    menu = client.get("/plugins/ctfd-owl/instances", headers=headers).json["instances"]
    assert len(menu) == 1 and menu[0]["status"] == "stopping"
    runtime.reconcile_host(host_id)
    assert not DBUtils.has_active_shared_session(entities.users[0], entities.challenge)
    assert client.get("/plugins/ctfd-owl/instances", headers=headers).json["instances"] == []
    assert not client.get(path, headers=headers).json["warm_available"]


def test_old_shared_cleanup_preserves_replacement_sessions(app, entities, fake_runtime):
    first_host = add_host("node-a")
    second_host = add_host("node-b")
    old = runtime.create_instance(None, entities.challenge, "shared", [(entities.challenge, 1)])
    runtime.reconcile_host(first_host)
    DBUtils.touch_shared_session(entities.users[0], entities.challenge)
    hosts.set_host_status("node-a", "offline")
    replacement = runtime.create_instance(None, entities.challenge, "shared", [(entities.challenge, 1)])
    runtime.reconcile_host(second_host)
    DBUtils.touch_shared_session(entities.users[0], entities.challenge)
    hosts.set_host_status("node-a", "online")
    runtime.reconcile_host(first_host)
    assert models.OwlInstances.query.get(old).status == "stopped"
    assert models.OwlInstances.query.get(replacement).status == "running"
    assert DBUtils.has_active_shared_session(entities.users[0], entities.challenge)
