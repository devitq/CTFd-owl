import os
import uuid

import docker
import pytest
import yaml
from CTFd.models import db

from conftest import DBUtils, docker_client, host_definition, hosts, models, runtime, specs


@pytest.mark.skipif(not os.environ.get("OWL_TEST_DOCKER_ENDPOINT"), reason="Set OWL_TEST_DOCKER_ENDPOINT for live Docker tests")
def test_docker_api_build_networking_repair_and_cleanup(app, entities, fake_runtime, monkeypatch, tmp_path):
    endpoint = os.environ["OWL_TEST_DOCKER_ENDPOINT"]
    image = os.environ.get("OWL_TEST_DOCKER_IMAGE", "alpine:3.20")
    client = docker.DockerClient(base_url=endpoint, timeout=30)
    failures = []
    check_response = docker.APIClient._raise_for_status

    def capture_failure(api, response):
        if response.status_code >= 400 and response.status_code != 404:
            failures.append(response.text)
        return check_response(api, response)

    monkeypatch.setattr(docker.APIClient, "_raise_for_status", capture_failure)
    network_name = "owl-test-proxy-" + uuid.uuid4().hex
    external = client.networks.create(network_name)
    monkeypatch.setattr(runtime, "DockerRuntime", docker_client.DockerRuntime)
    monkeypatch.setattr(specs, "__file__", str(tmp_path / "utils" / "task_spec.py"))
    root = tmp_path / "source" / "tasks" / "sanity-task"
    root.mkdir(parents=True)
    (root / "Dockerfile").write_text(f"FROM {image}\nCOPY marker /marker\nCMD [\"sleep\", \"300\"]\n")
    (root / "marker").write_text("uploaded context")
    (root / "seccomp.json").write_text('{"defaultAction":"SCMP_ACT_ALLOW"}')
    (root / "docker-compose.yml").write_text(yaml.safe_dump({
        "services": {
            "app": {
                "build": ".", "networks": ["net", "private"], "depends_on": ["backend"],
                "labels": {"owl.proxy": "true", "owl.proxy.port": "8080"},
                "environment": {"FLAG": "${FLAG}"}, "mem_limit": "64m", "pids_limit": 32, "cpus": 0.5,
                "volumes": [
                    "/cache",
                    {"type": "volume", "source": "data", "target": "/data", "volume": {"nocopy": True}},
                    {"type": "tmpfs", "target": "/scratch", "tmpfs": {"size": "8m", "mode": 448}},
                    {"type": "tmpfs", "target": "/locked", "tmpfs": {"size": "1m", "mode": 0}},
                ],
                "cap_drop": ["ALL"], "cap_add": ["CHOWN"], "read_only": True, "init": True,
                "security_opt": ["no-new-privileges:true", "seccomp=seccomp.json"], "group_add": [1000],
                "mem_reservation": "32m", "memswap_limit": "128m", "shm_size": "16m",
                "cpu_shares": 512, "cpuset": "0", "oom_score_adj": 200,
                "ulimits": {"nofile": {"soft": 1024, "hard": 2048}, "core": 0},
                "sysctls": {"net.ipv4.ip_unprivileged_port_start": "0"},
                "extra_hosts": {"owl-test": "192.0.2.1"},
                "logging": {"driver": "json-file", "options": {"max-size": "1m", "max-file": "2"}},
                "tmpfs": ["/tmp:size=8m,mode=1777"],
            },
            "backend": {"image": image, "command": ["sleep", "300"], "networks": ["private"]},
            "quota": {
                "image": image, "command": ["sleep", "300"], "networks": ["private"],
                "cpu_quota": 25000, "cpu_period": 50000, "devices": ["/dev/zero:/dev/owl-zero:r"],
                "device_cgroup_rules": ["c 1:5 r"],
            },
        },
        "networks": {"net": {"external": True}, "private": {}},
        "volumes": {"data": {}},
    }))
    definition = host_definition() | {"docker_endpoint": endpoint, "proxy_network": network_name}
    hosts.apply_hosts({"version": 1, "hosts": [definition]})
    host = models.OwlHosts.query.one()
    host_id = host.id
    installation = models.OwlRuntimeState.query.one().installation_id
    labels = {"label": f"owl.runtime.installation={installation}"}
    image_ids = set()
    try:
        DBUtils.save_all_configs([("docker_default_cpus", "0.25"), ("docker_default_memory", "32m")])
        host = models.OwlHosts.query.get(host_id)
        runtime.reconcile_host(host_id)
        assert host.status == "online"
        key = runtime.create_instance(entities.users[0], entities.challenge, "personal", [(entities.challenge, 1)])
        runtime.reconcile_host(host.id)
        instance = models.OwlInstances.query.get(key)
        assert instance.status == "running", host.last_error or instance.last_error
        service = models.OwlServiceContainers.query.filter_by(instance_id=key, service_name="app").one()
        container = client.containers.get(service.docker_id)
        image_ids.add(service.image_id)
        assert container.exec_run(["cat", "/marker"]).output.strip() == b"uploaded context"
        assert container.exec_run(["getent", "hosts", "backend"]).exit_code == 0
        config = container.attrs["HostConfig"]
        assert (config["Memory"], config["PidsLimit"], config["NanoCpus"]) == (67108864, 32, 500000000)
        assert config["CapAdd"] == ["CHOWN"] and config["CapDrop"] == ["ALL"]
        assert config["ReadonlyRootfs"] is True and config["Init"] is True
        assert config["MemoryReservation"] == 33554432 and config["MemorySwap"] == 134217728
        assert config["ShmSize"] == 16777216 and config["CpuShares"] == 512 and config["CpusetCpus"] == "0"
        assert config["OomScoreAdj"] == 200 and config["GroupAdd"] == ["1000"]
        assert "no-new-privileges:true" in config["SecurityOpt"]
        assert config["Sysctls"]["net.ipv4.ip_unprivileged_port_start"] == "0"
        assert config["LogConfig"]["Config"] == {"max-size": "1m", "max-file": "2"}
        assert container.exec_run(["sh", "-c", "ulimit -Sn; ulimit -Hn"]).output.splitlines() == [b"1024", b"2048"]
        assert container.exec_run(["touch", "/read-only"]).exit_code != 0
        assert container.exec_run(["touch", "/tmp/writable", "/scratch/writable", "/data/writable", "/cache/writable"]).exit_code == 0
        anonymous_volume = next(mount["Name"] for mount in container.attrs["Mounts"] if mount["Destination"] == "/cache")
        assert client.volumes.get(anonymous_volume).attrs["Labels"]["owl.runtime.instance"] == key
        assert b"192.0.2.1" in container.exec_run(["getent", "hosts", "owl-test"]).output
        assert container.exec_run(["stat", "-c", "%a", "/scratch", "/locked"]).output.splitlines() == [b"700", b"0"]
        quota = models.OwlServiceContainers.query.filter_by(instance_id=key, service_name="quota").one()
        quota_container = client.containers.get(quota.docker_id)
        quota_config = quota_container.attrs["HostConfig"]
        assert quota_config["NanoCpus"] == 0 and quota_config["CpuQuota"] == 25000 and quota_config["CpuPeriod"] == 50000
        assert quota_container.exec_run(["head", "-c", "4", "/dev/owl-zero"]).output == b"\0" * 4
        assert hosts.serialize_host(host)["allocated_cpus"] == 1.25
        backend = models.OwlServiceContainers.query.filter_by(instance_id=key, service_name="backend").one()
        backend_container = client.containers.get(backend.docker_id)
        backend_config = backend_container.attrs["HostConfig"]
        assert (backend_config["Memory"], backend_config["NanoCpus"]) == (33554432, 250000000)
        assert "app" not in container.attrs["NetworkSettings"]["Networks"][network_name]["Aliases"]
        assert any(value.startswith("FLAG=") for value in container.attrs["Config"]["Env"])
        service_id, backend_service_id = service.id, backend.id
        DBUtils.save_all_configs([("docker_default_cpus", "1"), ("docker_default_memory", "128m")])
        host = models.OwlHosts.query.get(host_id)
        service = models.OwlServiceContainers.query.get(service_id)
        backend = models.OwlServiceContainers.query.get(backend_service_id)
        backend_id = backend_container.id
        backend_container.remove(force=True)
        original_id = container.id
        container.remove(force=True)
        (root / "docker-compose.yml").write_text("services: {}\n")
        (root / "seccomp.json").unlink()
        runtime.reconcile_host(host.id)
        db.session.refresh(service)
        assert service.docker_id != original_id, failures
        replacement = client.containers.get(service.docker_id)
        replacement_config = replacement.attrs["HostConfig"]
        for field in (
            "CapAdd", "CapDrop", "ReadonlyRootfs", "Init", "SecurityOpt", "GroupAdd", "Memory",
            "MemoryReservation", "MemorySwap", "NanoCpus", "CpuShares", "CpusetCpus", "OomScoreAdj",
            "Ulimits", "ShmSize", "Sysctls", "LogConfig", "Tmpfs",
        ):
            assert replacement_config[field] == config[field], field
        assert replacement.exec_run(["test", "-f", "/data/writable"]).exit_code == 0
        assert replacement.exec_run(["test", "-f", "/cache/writable"]).exit_code != 0
        assert len(client.volumes.list(filters=labels)) == 3
        db.session.refresh(backend)
        assert backend.docker_id != backend_id
        repaired = client.containers.get(backend.docker_id).attrs["HostConfig"]
        assert (repaired["Memory"], repaired["NanoCpus"]) == (33554432, 250000000)
        replacement_id = service.docker_id
        service.docker_id = original_id
        db.session.commit()
        runtime.reconcile_host(host.id)
        db.session.refresh(service)
        assert service.docker_id == replacement_id
        hosts.set_host_status("node-a", "offline")
        hosts.set_host_status("node-a", "online")
        runtime.reconcile_host(host.id)
        assert models.OwlInstances.query.get(key).status == "stopped"
        assert models.OwlHosts.query.get(host.id).status == "online"
        assert client.containers.list(all=True, filters=labels) == []
        assert client.networks.list(filters=labels) == []
        assert client.volumes.list(filters=labels) == []
        assert client.networks.get(network_name)
    finally:
        for container in client.containers.list(all=True, filters=labels):
            container.remove(force=True, v=True)
        for collection in (client.networks, client.volumes):
            for resource in collection.list(filters=labels):
                resource.remove()
        external.remove()
        for image_id in image_ids:
            client.images.remove(image_id, force=True)
        for image in client.images.list(filters={"reference": f"owl-{installation[:8]}-*"}):
            client.images.remove(image.id, force=True)
        client.close()
