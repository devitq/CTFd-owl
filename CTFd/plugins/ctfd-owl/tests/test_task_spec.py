import pytest
import yaml

from conftest import specs


@pytest.mark.parametrize("dirname", ["sanity-task", "dynamic-task", "dynamic-multitask", "ssh-task"])
def test_existing_task_examples_compile(dirname):
    task = specs.load_task(f"tasks/{dirname}", {"FLAG": "one", "FLAG1": "one", "FLAG2": "two", "FLAG3": "three"})
    assert task["services"]
    assert all(service["metadata"]["proxy"]["enabled"] for service in task["services"].values())
    assert all("net" in service["networks"] for service in task["services"].values())
    assert task["networks"]["net"]["external"] is True


@pytest.mark.parametrize("value, expected", [
    ("$$FLAG", "$FLAG"),
    ("${MISSING:-fallback}", "fallback"),
    ("${EMPTY-fallback}", ""),
    ("${EMPTY:-fallback}", "fallback"),
    ("${FLAG:+yes}", "yes"),
    ("${FLAG}", "flag'with\nquotes"),
])
def test_environment_expansion(value, expected):
    assert specs.interpolate(value, {"FLAG": "flag'with\nquotes", "EMPTY": ""}) == expected


def test_unsupported_features_fail_before_allocation(tmp_path, monkeypatch):
    monkeypatch.setattr(specs, "__file__", str(tmp_path / "utils" / "task_spec.py"))
    root = tmp_path / "source" / "task"
    root.mkdir(parents=True)
    (root / "docker-compose.yml").write_text(yaml.safe_dump({
        "services": {"app": {"image": "example", "container_name": "shared-name"}},
    }))
    with pytest.raises(ValueError, match="Unsupported"):
        specs.load_task("task", {})


def test_private_networks_dependencies_and_resource_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(specs, "__file__", str(tmp_path / "utils" / "task_spec.py"))
    root = tmp_path / "source" / "task"
    root.mkdir(parents=True)
    (root / "docker-compose.yml").write_text(yaml.safe_dump({
        "services": {
            "app": {
                "image": "example", "depends_on": {"db": {"condition": "service_healthy"}},
                "networks": ["CTFD_PRIVATE_NETWORK"], "cpus": 0.5,
                "mem_limit": "64m", "pids_limit": 32,
            },
            "db": {
                "image": "example", "networks": ["CTFD_PRIVATE_NETWORK"],
                "healthcheck": {"test": ["CMD", "true"], "interval": "1s"},
            },
        },
        "networks": {"CTFD_PRIVATE_NETWORK": {}},
    }))
    task = specs.load_task("task", {})
    assert task["order"] == ["db", "app"]
    assert task["services"]["app"]["limits"] == {"nano_cpus": 500000000, "mem_limit": 67108864, "pids_limit": 32}
    assert task["services"]["db"]["healthcheck"]["interval"] == 1000000000


@pytest.mark.parametrize("configs, expected", [
    ({}, {}),
    ({"docker_default_cpus": "", "docker_default_memory": None}, {}),
    ({"docker_default_cpus": " 0.25 ", "docker_default_memory": " 128M "},
     {"nano_cpus": 250000000, "mem_limit": 134217728}),
    ({"docker_default_cpus": 1.5}, {"nano_cpus": 1500000000}),
    ({"docker_default_memory": 67108864}, {"mem_limit": 67108864}),
])
def test_default_resource_settings(configs, expected):
    assert specs.default_resource_limits(configs) == expected


def test_compose_defaults_apply_independently_and_preserve_explicit_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(specs, "__file__", str(tmp_path / "utils" / "task_spec.py"))
    root = tmp_path / "source" / "task"
    root.mkdir(parents=True)
    services = {
        "omitted": {},
        "cpu": {"cpus": 1},
        "memory": {"mem_limit": "64m"},
        "deploy": {"deploy": {"resources": {"limits": {"cpus": "0.75", "memory": "32m", "pids": 24}}}},
        "deploy_cpu": {"deploy": {"resources": {"limits": {"cpus": "0.125"}}}},
        "deploy_memory": {"deploy": {"resources": {"limits": {"memory": "16m"}}}},
        "empty": {"cpus": None, "mem_limit": None},
    }
    (root / "docker-compose.yml").write_text(yaml.safe_dump({
        "services": {name: {"image": "example", **service} for name, service in services.items()},
    }))
    defaults = {"nano_cpus": 250000000, "mem_limit": 134217728}
    task = specs.load_task("task", {}, default_limits=defaults)
    limits = {name: service["limits"] for name, service in task["services"].items()}
    assert limits == {
        "omitted": defaults,
        "cpu": {"nano_cpus": 1000000000, "mem_limit": 134217728},
        "memory": {"nano_cpus": 250000000, "mem_limit": 67108864},
        "deploy": {"nano_cpus": 750000000, "mem_limit": 33554432, "pids_limit": 24},
        "deploy_cpu": {"nano_cpus": 125000000, "mem_limit": 134217728},
        "deploy_memory": {"nano_cpus": 250000000, "mem_limit": 16777216},
        "empty": defaults,
    }
    assert defaults == {"nano_cpus": 250000000, "mem_limit": 134217728}
    without_defaults = specs.load_task("task", {})
    assert without_defaults["services"]["omitted"]["limits"] == {}
    assert without_defaults["services"]["cpu"]["limits"] == {"nano_cpus": 1000000000}


@pytest.mark.parametrize("service", [
    {"cpus": 0},
    {"mem_limit": 0},
    {"deploy": {"resources": {"limits": {"cpus": -1}}}},
    {"cpus": 1, "deploy": {"resources": {"limits": {"cpus": 2}}}},
    {"mem_limit": "64m", "deploy": {"resources": {"limits": {"memory": "128m"}}}},
])
def test_defaults_do_not_hide_invalid_or_conflicting_compose_limits(service):
    with pytest.raises(ValueError):
        specs.normalize_resources(service, {"nano_cpus": 250000000, "mem_limit": 67108864})
