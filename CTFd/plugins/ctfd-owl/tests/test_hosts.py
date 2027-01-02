import datetime
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
import yaml
from CTFd.models import Users, db
from CTFd.utils.security.auth import generate_user_token

from conftest import DBUtils, add_host, host_definition, hosts, models, runtime


def launch(entities, owner=0):
    return runtime.create_instance(entities.users[owner], entities.challenge, "personal", [(entities.challenge, 1)])


def test_yaml_upsert_is_atomic_and_preserves_offline_state(app):
    document = {"version": 1, "hosts": [host_definition()]}
    hosts.apply_hosts(yaml.safe_dump(document))
    hosts.set_host_status("node-a", "offline")
    hosts.apply_hosts(document)
    assert models.OwlHosts.query.count() == 1
    assert models.OwlHosts.query.one().status == "offline"
    hosts.apply_hosts({"version": 1, "hosts": [{"key": "node-a", "max_containers": 3}]})
    assert models.OwlHosts.query.one().max_containers == 3
    hosts.apply_hosts(document)
    assert models.OwlHosts.query.one().max_containers == 8
    invalid = {"version": 1, "hosts": [{"key": "node-a", "max_containers": 1}, host_definition("node-b") | {"status": "online"}]}
    with pytest.raises(ValueError):
        hosts.apply_hosts(invalid)
    assert models.OwlHosts.query.one().max_containers == 8
    hosts.apply_hosts({"version": 1, "hosts": []})
    assert models.OwlHosts.query.count() == 1


def test_yaml_validation_has_no_side_effects(app):
    result = hosts.apply_hosts({"version": 1, "hosts": [host_definition()]}, validate_only=True)
    assert result[0]["key"] == "node-a"
    assert models.OwlHosts.query.count() == 0


def test_round_robin_reserves_complete_deployments(app, entities):
    first = add_host("node-a", 3)
    second = add_host("node-b", 6)
    ids = [launch(entities, owner) for owner in range(3)]
    assert [models.OwlInstances.query.get(key).host_id for key in ids] == [first, second, second]
    for key in ids:
        services = models.OwlServiceContainers.query.filter_by(instance_id=key).all()
        assert len(services) == 2
        assert len({service.host_id for service in services}) == 1
    assert DBUtils.get_all_alive_container_count() == 6
    with pytest.raises(ValueError, match="No healthy host"):
        launch(entities, 3)


def test_concurrent_launches_do_not_overbook(app, entities):
    add_host(maximum=2)
    users, challenge_id = entities.users[:2], entities.challenge
    db.session.remove()

    def run(user_id):
        with app.app_context():
            try:
                return runtime.create_instance(user_id, challenge_id, "personal", [(challenge_id, 1)])
            except ValueError:
                return None
            finally:
                db.session.remove()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(run, users))
    assert sum(result is not None for result in results) == 1
    assert models.OwlServiceContainers.query.filter_by(removed=False).count() == 2


def test_unproxied_services_count_and_multitask_rows_do_not(app, entities, monkeypatch):
    add_host(maximum=2)
    actual_loader = runtime.load_task

    def load(*args, **kwargs):
        task = actual_loader(*args, **kwargs)
        task["services"]["bot"]["metadata"]["proxy"]["enabled"] = False
        return task

    monkeypatch.setattr(runtime, "load_task", load)
    child = models.DynamicCheckChallenge(
        name="Child", category="web", value=100, type="dynamic_check_docker", dirname="tasks/sanity-task",
    )
    db.session.add(child)
    db.session.commit()
    key = runtime.create_instance(entities.users[0], entities.challenge, "personal", [(entities.challenge, 1), (child.id, 2)])
    assert models.OwlServiceContainers.query.filter_by(instance_id=key).count() == 2
    assert models.OwlContainers.query.filter_by(instance_id=key).count() == 2
    assert DBUtils.get_alive_instance_count_for_user(entities.users[0]) == 1
    with pytest.raises(ValueError, match="No healthy host"):
        launch(entities, 1)


def test_host_resource_totals_count_physical_allocations_until_cleanup(app, entities, fake_runtime, monkeypatch):
    first = add_host("node-a")
    second = add_host("node-b")
    actual_loader = runtime.load_task

    def load(*args, **kwargs):
        task = actual_loader(*args, **kwargs)
        task["services"]["service"]["limits"] = {"nano_cpus": 250000000, "mem_limit": 64 * 1024 ** 2}
        task["services"]["bot"]["limits"] = {"nano_cpus": 500000000, "mem_limit": 32 * 1024 ** 2}
        task["services"]["bot"]["metadata"]["proxy"]["enabled"] = False
        return task

    monkeypatch.setattr(runtime, "load_task", load)
    child = models.DynamicCheckChallenge(
        name="Linked task", category="web", value=100, type="dynamic_check_docker", dirname="tasks/sanity-task",
    )
    db.session.add(child)
    db.session.commit()
    key = runtime.create_instance(
        entities.users[0], entities.challenge, "personal", [(entities.challenge, 1), (child.id, 2)],
    )
    launch(entities, 1)
    token = generate_user_token(
        Users.query.get(entities.users[0]), expiration=hosts.utcnow() + datetime.timedelta(days=1),
    ).value
    headers = {"Authorization": f"Token {token}", "Content-Type": "application/json"}
    client = app.test_client()

    def allocation(host_key):
        response = client.get("/plugins/ctfd-owl/admin/hosts/" + host_key, headers=headers)
        assert response.status_code == 200
        host = response.json["host"]
        return host["allocated_cpus"], host["allocated_memory_bytes"], host["allocated_containers"]

    expected = (0.75, 96 * 1024 ** 2, 2)
    assert allocation("node-a") == expected
    assert allocation("node-b") == expected
    runtime.reconcile_host(first)
    runtime.stop_instances(instance_ids=[key])
    fake_runtime.fail_frp = True
    runtime.reconcile_host(first)
    assert allocation("node-a") == expected
    fake_runtime.fail_frp = False
    models.OwlHosts.query.get(first).retry_at = None
    db.session.commit()
    runtime.reconcile_host(first)
    assert allocation("node-a") == (0, 0, 0)
    assert allocation("node-b") == expected
    assert models.OwlInstances.query.filter_by(host_id=second).one().status == "pending"


def test_host_resource_totals_identify_missing_limits(app, entities):
    host_id = add_host()
    host = models.OwlHosts.query.get(host_id)
    empty = hosts.serialize_host(host)
    assert empty["allocated_cpus"] == empty["allocated_memory_bytes"] == 0
    assert empty["cpu_limit_missing_count"] == empty["memory_limit_missing_count"] == 0
    key = launch(entities)
    services = models.OwlServiceContainers.query.filter_by(instance_id=key).order_by(models.OwlServiceContainers.id).all()
    services[0].limits = json.dumps({"nano_cpus": 125000000})
    services[1].limits = json.dumps({"mem_limit": 128 * 1024 ** 2})
    db.session.commit()
    totals = hosts.serialize_host(host)
    assert totals["allocated_cpus"] == 0.125
    assert totals["allocated_memory_bytes"] == 128 * 1024 ** 2
    assert totals["cpu_limit_missing_count"] == totals["memory_limit_missing_count"] == 1


def test_failover_relaunch_and_recovery_cleanup(app, entities, fake_runtime):
    first = add_host("node-a")
    second = add_host("node-b")
    key = launch(entities)
    runtime.reconcile_host(first)
    assert models.OwlInstances.query.get(key).status == "running"
    hosts.set_host_status("node-a", "offline")
    assert models.OwlInstances.query.get(key).status == "orphaned"
    assert DBUtils.get_current_containers(entities.users[0]) is None
    replacement = launch(entities)
    assert models.OwlInstances.query.get(replacement).host_id == second
    hosts.set_host_status("node-a", "online")
    assert models.OwlHosts.query.get(first).status == "recovering"
    runtime.reconcile_host(first)
    assert models.OwlHosts.query.get(first).status == "online"
    assert models.OwlInstances.query.get(key).status == "stopped"
    assert models.OwlServiceContainers.query.filter_by(instance_id=key, removed=False).count() == 0
    assert fake_runtime.proxies[first] == set()
    assert models.OwlInstances.query.get(replacement).desired_state == "running"


def test_failed_cleanup_keeps_host_unschedulable_and_reservations(app, entities, fake_runtime):
    host_id = add_host()
    key = launch(entities)
    runtime.reconcile_host(host_id)
    hosts.set_host_status("node-a", "offline")
    hosts.set_host_status("node-a", "online")
    fake_runtime.fail_remove = True
    runtime.reconcile_host(host_id)
    assert models.OwlHosts.query.get(host_id).status == "recovering"
    assert models.OwlInstances.query.get(key).status == "orphaned"
    assert models.OwlServiceContainers.query.filter_by(instance_id=key, removed=False).count() == 2


def test_offline_during_launch_fences_late_resources(app, entities, fake_runtime):
    host_id = add_host()
    key = launch(entities)
    fake_runtime.after_create = lambda: hosts.set_host_status("node-a", "offline")
    runtime.reconcile_host(host_id)
    assert models.OwlInstances.query.get(key).status == "orphaned"
    assert fake_runtime.containers
    hosts.set_host_status("node-a", "online")
    runtime.reconcile_host(host_id)
    assert fake_runtime.containers == {}
    assert models.OwlHosts.query.get(host_id).status == "online"


def test_stop_during_proxy_update_does_not_release_live_containers(app, entities, fake_runtime):
    host_id = add_host()
    key = launch(entities)
    fake_runtime.after_proxy = lambda: runtime.stop_instances(instance_ids=[key])
    runtime.reconcile_host(host_id)
    assert models.OwlServiceContainers.query.filter_by(instance_id=key, removed=False).count() == 2
    runtime.reconcile_host(host_id)
    assert models.OwlServiceContainers.query.filter_by(instance_id=key, removed=False).count() == 0


def test_failed_frp_reload_keeps_cleanup_records(app, entities, fake_runtime):
    host_id = add_host()
    key = launch(entities)
    runtime.reconcile_host(host_id)
    runtime.stop_instances(instance_ids=[key])
    fake_runtime.fail_frp = True
    runtime.reconcile_host(host_id)
    assert models.OwlInstances.query.get(key).status == "stopping"
    assert models.OwlServiceContainers.query.filter_by(instance_id=key, removed=False).count() == 2


def test_host_credentials_are_not_returned_by_admin_api(app, entities, monkeypatch):
    monkeypatch.setenv("TEST_FRP_PASSWORD", "private-password")
    token = generate_user_token(
        Users.query.get(entities.users[0]), expiration=hosts.utcnow() + datetime.timedelta(days=1),
    ).value
    headers = {"Authorization": f"Token {token}", "Content-Type": "application/json"}
    client = app.test_client()
    assert client.get("/plugins/ctfd-owl/admin/hosts", headers={"Content-Type": "application/json"}).status_code == 403
    response = client.post("/plugins/ctfd-owl/admin/hosts", json=host_definition(), headers=headers)
    assert response.status_code == 201
    response = client.get("/plugins/ctfd-owl/admin/hosts", headers=headers)
    assert response.status_code == 200
    assert "private-password" not in response.get_data(as_text=True)
    assert response.json["hosts"][0]["frp_password_ref"] == "env:TEST_FRP_PASSWORD"
    player_token = generate_user_token(
        Users.query.get(entities.users[1]), expiration=hosts.utcnow() + datetime.timedelta(days=1),
    ).value
    response = app.test_client().post(
        "/plugins/ctfd-owl/admin/hosts/node-a/offline", json={},
        headers={"Authorization": f"Token {player_token}"},
    )
    assert response.status_code == 403


def test_endpoint_change_with_reserved_resources_is_rejected(app, entities):
    add_host()
    launch(entities)
    with pytest.raises(ValueError, match="Drain"):
        hosts.apply_hosts({"version": 1, "hosts": [{"key": "node-a", "docker_endpoint": "tcp://other:2376"}]})


def test_offline_node_loses_proxies_even_when_docker_is_unreachable(app, entities, fake_runtime):
    host_id = add_host()
    key = launch(entities)
    runtime.reconcile_host(host_id)
    hosts.set_host_status("node-a", "offline")
    fake_runtime.fail_docker = True
    runtime.reconcile_host(host_id)
    assert fake_runtime.proxies[host_id] == set()
    assert models.OwlInstances.query.get(key).status == "orphaned"
    assert models.OwlServiceContainers.query.filter_by(instance_id=key, removed=False).count() == 2
    assert models.OwlHosts.query.get(host_id).docker_status == "unknown"


def test_partial_launch_failure_does_not_block_other_instances(app, entities, fake_runtime):
    host_id = add_host()
    first, second = launch(entities, 0), launch(entities, 1)

    def fail():
        raise RuntimeError("Simulated lost create response")

    fake_runtime.after_create = fail
    runtime.reconcile_host(host_id)
    assert models.OwlInstances.query.get(first).desired_state == "absent"
    assert models.OwlInstances.query.get(second).status == "running"
    models.OwlHosts.query.get(host_id).retry_at = None
    db.session.commit()
    runtime.reconcile_host(host_id)
    assert models.OwlInstances.query.get(first).status == "stopped"
    assert models.OwlInstances.query.get(second).status == "running"


def test_legacy_rows_are_adopted_once_and_flags_are_preserved(app, entities, fake_runtime):
    DBUtils.save_all_configs([
        ("docker_api_url", "unix:///var/run/docker.sock"),
        ("frpc_config_template", 'serverAddr = "frps"'),
    ])
    rows = [
        models.OwlContainers(
            user_id=entities.users[0], challenge_id=entities.challenge,
            name=f"u{entities.users[0]}_c{entities.challenge}_sanity-task-service-1",
            docker_id="old-identity", flag="old-flag", port=20000,
        ),
    ]
    db.session.add_all(rows)
    models.OwlRuntimeState.query.one().schema_version = 0
    db.session.commit()
    hosts.initialize_runtime()
    hosts.initialize_runtime()
    assert models.OwlInstances.query.count() == 1
    assert models.OwlServiceContainers.query.count() == 1
    row = models.OwlContainers.query.one()
    assert row.flag == "old-flag"
    assert row.instance_id != "old-identity"
    assert row.service_id is not None
    runtime.reconcile_host(row.instance.host_id)
    assert models.OwlContainers.query.one().service.docker_id == "b" * 64


def test_shared_failover_ends_old_sessions(app, entities, fake_runtime):
    host_id = add_host()
    key = runtime.create_instance(None, entities.challenge, "shared", [(entities.challenge, 1)])
    DBUtils.touch_shared_session(entities.users[1], entities.challenge)
    runtime.reconcile_host(host_id)
    assert DBUtils.has_active_shared_session(entities.users[1], entities.challenge)
    hosts.set_host_status("node-a", "offline")
    assert not DBUtils.has_active_shared_session(entities.users[1], entities.challenge)
    assert models.OwlInstances.query.get(key).status == "orphaned"


def test_admin_pages_and_per_instance_addresses(app, entities, fake_runtime):
    host_id = add_host()
    key = launch(entities)
    runtime.reconcile_host(host_id)
    token = generate_user_token(
        Users.query.get(entities.users[0]), expiration=hosts.utcnow() + datetime.timedelta(days=1),
    ).value
    client = app.test_client()
    headers = {"Authorization": f"Token {token}", "Content-Type": "application/json"}
    response = client.get("/plugins/ctfd-owl/instances", headers=headers)
    assert response.status_code == 200
    assert response.json["instances"][0]["address"] == "node-a.example.org"
    assert response.json["instances"][0]["services"][0]["proxy_status"] == "ready"
    assert response.json["instances"][0]["services"][0]["health_status"] == "none"
    response = client.get("/plugins/ctfd-owl/admin/hosts/node-a", headers=headers)
    assert len(response.json["host"]["containers"]) == 2
    assert all(container["docker_id"] for container in response.json["host"]["containers"])
    for path in ("/admin/hosts", "/admin/containers", "/admin/settings"):
        response = client.get("/plugins/ctfd-owl" + path)
        assert response.status_code == 200
    hosts.set_host_status("node-a", "offline")
    response = client.get("/plugins/ctfd-owl/container", query_string={"challenge_id": entities.challenge}, headers=headers)
    assert response.json["orphaned"] is True
    assert models.OwlInstances.query.get(key).status == "orphaned"


def test_launch_api_returns_pending_and_queues_cleanup(app, entities, fake_runtime):
    host_id = add_host()
    token = generate_user_token(
        Users.query.get(entities.users[0]), expiration=hosts.utcnow() + datetime.timedelta(days=1),
    ).value
    headers = {"Authorization": f"Token {token}", "Content-Type": "application/json"}
    client = app.test_client()
    path = f"/plugins/ctfd-owl/container?challenge_id={entities.challenge}"
    response = client.post(path, json={}, headers=headers)
    assert response.status_code == 202, response.json
    response = client.get(path, headers=headers)
    assert response.json["containers_data"][0]["status"] == "pending"
    assert response.json["containers_data"][0]["health_status"] == "unknown"
    runtime.reconcile_host(host_id)
    response = client.get(path, headers=headers)
    assert response.json["containers_data"][0]["status"] == "running"
    assert response.json["containers_data"][0]["health_status"] == "none"
    assert response.json["containers_data"][0]["address"] == "node-a.example.org"
    with client.session_transaction() as session:
        session.pop("limit", None)
    response = client.delete(path, json={}, headers=headers)
    assert response.status_code == 202
    assert models.OwlInstances.query.one().desired_state == "absent"
    assert models.OwlServiceContainers.query.filter_by(removed=False).count() == 2
    runtime.reconcile_host(host_id)
    assert models.OwlInstances.query.one().status == "stopped"


def test_fast_reconciliation_follows_health_proxy_and_cleanup_transitions(app, entities, fake_runtime):
    host_id = add_host("node-a")
    idle_id = add_host("node-b")
    idle_checked_at = models.OwlHosts.query.get(idle_id).checked_at
    key = launch(entities)
    fake_runtime.health_status = "starting"
    fake_runtime.proxy_status = "pending"
    runtime.reconcile_all(app, pending_only=True)
    db.session.expire_all()
    assert models.OwlInstances.query.get(key).status == "starting"
    assert fake_runtime.proxies[host_id] == set()
    assert models.OwlHosts.query.get(idle_id).checked_at == idle_checked_at

    fake_runtime.health_status = "healthy"
    runtime.reconcile_all(app, pending_only=True)
    db.session.expire_all()
    assert models.OwlInstances.query.get(key).status == "starting"
    assert fake_runtime.proxies[host_id]

    fake_runtime.proxy_status = "ready"
    runtime.reconcile_all(app, pending_only=True)
    db.session.expire_all()
    assert models.OwlInstances.query.get(key).status == "running"
    checked_at = models.OwlHosts.query.get(host_id).checked_at
    runtime.reconcile_all(app, pending_only=True)
    db.session.expire_all()
    assert models.OwlHosts.query.get(host_id).checked_at == checked_at

    runtime.stop_instances(instance_ids=[key])
    runtime.reconcile_all(app, pending_only=True)
    db.session.expire_all()
    assert models.OwlInstances.query.get(key).status == "stopped"
    assert models.OwlServiceContainers.query.filter_by(instance_id=key, removed=False).count() == 0
    assert fake_runtime.containers == {}
    assert fake_runtime.proxies[host_id] == set()


def test_fast_reconciliation_respects_host_backoff_and_lease(app, entities, fake_runtime):
    host_id = add_host()
    key = launch(entities)
    host = models.OwlHosts.query.get(host_id)
    host.retry_at = hosts.utcnow() + datetime.timedelta(minutes=1)
    db.session.commit()
    runtime.reconcile_all(app, pending_only=True)
    db.session.expire_all()
    assert models.OwlInstances.query.get(key).status == "pending"
    assert fake_runtime.events == []

    host = models.OwlHosts.query.get(host_id)
    host.retry_at = None
    host.lease_token = "another-worker"
    host.lease_until = hosts.utcnow() + datetime.timedelta(minutes=1)
    db.session.commit()
    runtime.reconcile_all(app, pending_only=True)
    db.session.expire_all()
    assert models.OwlInstances.query.get(key).status == "pending"
    assert fake_runtime.events == []

    models.OwlHosts.query.get(host_id).lease_until = hosts.utcnow() - datetime.timedelta(seconds=1)
    db.session.commit()
    runtime.reconcile_all(app, pending_only=True)
    db.session.expire_all()
    assert models.OwlInstances.query.get(key).status == "running"


def test_orphaned_flags_are_rejected(app, entities, fake_runtime):
    from flask import request, session
    from conftest import owl

    host_id = add_host()
    key = launch(entities)
    runtime.reconcile_host(host_id)
    challenge = models.DynamicCheckChallenge.query.get(entities.challenge)
    flag = models.OwlContainers.query.filter_by(instance_id=key).first().flag
    with app.test_request_context(json={"submission": flag}):
        session["id"] = entities.users[0]
        assert owl.DynamicCheckValueChallenge.attempt(challenge, request)[0] is True
        hosts.set_host_status("node-a", "offline")
        assert owl.DynamicCheckValueChallenge.attempt(challenge, request)[0] is False


def test_existing_schema_is_upgraded_before_legacy_adoption(app, entities):
    with db.engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE owl_containers")
        connection.exec_driver_sql("""
            CREATE TABLE owl_containers (
                id INTEGER PRIMARY KEY,
                name VARCHAR(128), user_id INTEGER, challenge_id INTEGER,
                docker_id VARCHAR(32), ip VARCHAR(32), port INTEGER,
                start_time DATETIME NOT NULL, renew_count INTEGER NOT NULL,
                flag VARCHAR(128) NOT NULL
            )
        """)
        connection.exec_driver_sql(
            "INSERT INTO owl_containers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (1, "legacy-service-1", entities.users[0], entities.challenge, "legacy-id", "", 20000,
             hosts.utcnow(), 0, "preserved-flag"),
        )
    models.OwlRuntimeState.query.one().schema_version = 0
    db.session.commit()
    DBUtils.ensure_schema()
    hosts.initialize_runtime()
    row = models.OwlContainers.query.one()
    assert row.flag == "preserved-flag"
    assert row.instance_mode == "personal"
    assert row.labels == "{}"
    assert row.instance is not None
    assert row.service is not None
    assert models.OwlRuntimeState.query.one().schema_version == 1


def test_shared_endpoints_are_rejected_atomically(app):
    first = host_definition("node-a")
    second = host_definition("node-b") | {"frp_endpoint": first["frp_endpoint"]}
    with pytest.raises(ValueError, match="own frp_endpoint"):
        hosts.apply_hosts({"version": 1, "hosts": [first, second]})
    assert models.OwlHosts.query.count() == 0


def test_long_public_addresses_respect_legacy_column_limits(app, entities):
    host_id = add_host()
    address = "worker-1.challenges.long-competition-name.example.org"
    models.OwlHosts.query.get(host_id).public_address = address
    db.session.commit()
    key = launch(entities)
    rows = models.OwlContainers.query.filter_by(instance_id=key).all()
    assert all(row.public_address == address for row in rows)
    maximum = models.OwlContainers.__table__.c.ip.type.length
    assert all(len(row.ip or "") <= maximum for row in rows)
