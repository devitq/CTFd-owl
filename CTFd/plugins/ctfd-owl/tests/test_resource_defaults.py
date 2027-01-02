import datetime
import json

import pytest
import yaml
from CTFd.models import Users, db
from CTFd.utils.security.auth import generate_user_token

from conftest import DBUtils, add_host, hosts, models, runtime, specs


@pytest.fixture
def admin_headers(entities):
    token = generate_user_token(
        Users.query.get(entities.users[0]), expiration=hosts.utcnow() + datetime.timedelta(days=1),
    ).value
    return {"Authorization": f"Token {token}", "Content-Type": "application/json"}


@pytest.mark.parametrize("key, value", [
    ("docker_default_cpus", 0),
    ("docker_default_cpus", -1),
    ("docker_default_cpus", "0.001"),
    ("docker_default_cpus", "NaN"),
    ("docker_default_cpus", "Infinity"),
    ("docker_default_cpus", "1e1000"),
    ("docker_default_cpus", "10000000000"),
    ("docker_default_cpus", True),
    ("docker_default_cpus", {}),
    ("docker_default_memory", "0"),
    ("docker_default_memory", "-64m"),
    ("docker_default_memory", "1m"),
    ("docker_default_memory", "unknown"),
    ("docker_default_memory", "NaNm"),
    ("docker_default_memory", "Infinityg"),
    ("docker_default_memory", "999999999999g"),
    ("docker_default_memory", 67108864.5),
    ("docker_default_memory", False),
    ("docker_default_memory", []),
])
def test_invalid_defaults_reject_entire_settings_update(app, admin_headers, key, value):
    DBUtils.save_all_configs([
        ("docker_default_cpus", "0.5"), ("docker_default_memory", "128m"),
    ])
    before = DBUtils.get_all_configs()
    response = app.test_client().patch("/plugins/ctfd-owl/admin/settings", headers=admin_headers, json={
        "docker_timeout": "7200", key: value,
    })
    assert response.status_code == 400
    assert response.json["success"] is False
    assert "Default" in response.json["msg"]
    assert DBUtils.get_all_configs() == before


def test_default_settings_round_trip_partial_update_and_clear(app, admin_headers):
    client = app.test_client()
    path = "/plugins/ctfd-owl/admin/settings"
    response = client.patch(path, headers=admin_headers, json={
        "docker_default_cpus": 0.5, "docker_default_memory": " 256m ",
    })
    assert response.status_code == 200
    configs = DBUtils.get_all_configs()
    assert configs["docker_default_cpus"] == "0.5"
    assert configs["docker_default_memory"] == "256m"
    html = client.get(path, headers=admin_headers).get_data(as_text=True)
    assert 'name="docker_default_cpus"' in html
    assert 'value="0.5"' in html
    assert 'name="docker_default_memory"' in html
    assert 'value="256m"' in html
    assert client.patch(path, headers=admin_headers, json={"docker_default_cpus": ""}).status_code == 200
    assert specs.default_resource_limits(DBUtils.get_all_configs()) == {"mem_limit": 268435456}
    assert client.patch(path, headers=admin_headers, json={"docker_default_memory": None}).status_code == 200
    assert specs.default_resource_limits(DBUtils.get_all_configs()) == {}
    assert client.patch(path, headers=admin_headers, json={"docker_default_cpus": "   "}).status_code == 200
    assert DBUtils.get_all_configs()["docker_default_cpus"] == ""


def test_settings_reject_non_object_payload(app, admin_headers):
    before = DBUtils.get_all_configs()
    response = app.test_client().patch("/plugins/ctfd-owl/admin/settings", headers=admin_headers, json=[])
    assert response.status_code == 400
    assert response.json["success"] is False
    assert DBUtils.get_all_configs() == before


@pytest.mark.parametrize("mode", ["personal", "shared"])
def test_effective_limits_are_snapshotted_and_counted_per_physical_service(
    app, entities, admin_headers, fake_runtime, monkeypatch, tmp_path, mode,
):
    monkeypatch.setattr(specs, "__file__", str(tmp_path / "utils" / "task_spec.py"))
    root = tmp_path / "source" / "tasks" / "sanity-task"
    root.mkdir(parents=True)
    (root / "docker-compose.yml").write_text(yaml.safe_dump({
        "services": {
            "web": {
                "image": "example", "networks": ["net"],
                "labels": {"owl.proxy": "true", "owl.proxy.port": "8080"},
            },
            "worker": {"image": "example", "cpus": 0.5},
            "backend": {"image": "example", "deploy": {"resources": {"limits": {"memory": "32m"}}}},
        },
        "networks": {"net": {"external": True}},
    }))
    host_id = add_host()
    client = app.test_client()
    path = "/plugins/ctfd-owl/admin/settings"
    assert client.patch(path, headers=admin_headers, json={
        "docker_default_cpus": "0.25", "docker_default_memory": "64m",
    }).status_code == 200
    linked = models.DynamicCheckChallenge(
        name="Linked", category="web", value=100, type="dynamic_check_docker", dirname="tasks/sanity-task",
    )
    db.session.add(linked)
    db.session.commit()
    tasks = [(entities.challenge, 1), (linked.id, 2)]
    key = runtime.create_instance(entities.users[0], entities.challenge, mode, tasks)
    expected = {
        "web": {"nano_cpus": 250000000, "mem_limit": 67108864},
        "worker": {"nano_cpus": 500000000, "mem_limit": 67108864},
        "backend": {"nano_cpus": 250000000, "mem_limit": 33554432},
    }

    def recorded_limits():
        return {
            service.service_name: json.loads(service.limits)
            for service in models.OwlServiceContainers.query.filter_by(instance_id=key).all()
        }

    def allocation():
        host = hosts.serialize_host(models.OwlHosts.query.get(host_id))
        return host["allocated_cpus"], host["allocated_memory_bytes"], host["cpu_limit_missing_count"], host["memory_limit_missing_count"]

    assert recorded_limits() == expected
    assert allocation() == (1, 160 * 1024 ** 2, 0, 0)
    assert client.patch(path, headers=admin_headers, json={
        "docker_default_cpus": "1", "docker_default_memory": "128m",
    }).status_code == 200
    runtime.reconcile_host(host_id)
    instance = models.OwlInstances.query.get(key)
    assert instance.status == "running"
    assert {name: service["limits"] for name, service in json.loads(instance.spec)["services"].items()} == expected
    assert recorded_limits() == expected
    assert allocation() == (1, 160 * 1024 ** 2, 0, 0)
    next_key = runtime.create_instance(entities.users[1], entities.challenge, mode, tasks)
    next_spec = json.loads(models.OwlInstances.query.get(next_key).spec)
    assert next_spec["services"]["web"]["limits"] == {"nano_cpus": 1000000000, "mem_limit": 134217728}
    assert next_spec["services"]["worker"]["limits"] == {"nano_cpus": 500000000, "mem_limit": 134217728}
    assert next_spec["services"]["backend"]["limits"] == {"nano_cpus": 1000000000, "mem_limit": 33554432}
    assert allocation() == (3.5, 448 * 1024 ** 2, 0, 0)


def test_cpu_quota_allocation_and_runtime_options_are_snapshotted(app, entities, fake_runtime, monkeypatch, tmp_path):
    monkeypatch.setattr(specs, "__file__", str(tmp_path / "utils" / "task_spec.py"))
    root = tmp_path / "source" / "tasks" / "sanity-task"
    root.mkdir(parents=True)
    path = root / "docker-compose.yml"
    path.write_text(yaml.safe_dump({"services": {
        "quota": {"image": "example", "cpu_quota": 25000, "cpu_period": 50000, "cap_add": ["SYS_PTRACE"]},
        "default": {"image": "example", "cpu_shares": 512, "read_only": True, "tmpfs": "/tmp"},
        "unlimited": {"image": "example", "cpu_quota": -1},
    }}))
    DBUtils.save_all_configs([("docker_default_cpus", "0.25"), ("docker_default_memory", "32m")])
    host_id = add_host()
    key = runtime.create_instance(entities.users[0], entities.challenge, "personal", [(entities.challenge, 1)])
    saved = json.loads(models.OwlInstances.query.get(key).spec)
    quota = saved["services"]["quota"]
    assert quota["limits"] == {"cpu_quota": 25000, "cpu_period": 50000, "mem_limit": 33554432}
    assert quota["container_options"]["cap_add"] == ["SYS_PTRACE"]
    allocation = hosts.serialize_host(models.OwlHosts.query.get(host_id))
    assert allocation["allocated_cpus"] == 0.75
    assert allocation["cpu_limit_missing_count"] == 1
    assert allocation["allocated_containers"] == 3
    path.write_text("services: {}\n")
    runtime.reconcile_host(host_id)
    instance = models.OwlInstances.query.get(key)
    assert instance.status == "running"
    assert json.loads(instance.spec) == saved


@pytest.mark.parametrize("options", [
    {"cap_add": ["TYPO"]}, {"mem_reservation": "128m", "mem_limit": "64m"},
    {"ulimits": {"nofile": {"soft": 1024, "hard": 512}}},
])
def test_invalid_container_options_do_not_reserve_capacity(app, entities, monkeypatch, tmp_path, options):
    monkeypatch.setattr(specs, "__file__", str(tmp_path / "utils" / "task_spec.py"))
    root = tmp_path / "source" / "tasks" / "sanity-task"
    root.mkdir(parents=True)
    (root / "docker-compose.yml").write_text(yaml.safe_dump({
        "services": {"app": {"image": "example", **options}},
    }))
    host_id = add_host()
    with pytest.raises(ValueError):
        runtime.create_instance(entities.users[0], entities.challenge, "personal", [(entities.challenge, 1)])
    assert models.OwlInstances.query.count() == 0
    assert models.OwlServiceContainers.query.count() == 0
    assert hosts.serialize_host(models.OwlHosts.query.get(host_id))["allocated_containers"] == 0
