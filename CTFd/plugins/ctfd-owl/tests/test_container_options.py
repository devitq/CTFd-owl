import json
from types import SimpleNamespace

import pytest
import yaml
from docker.models.containers import _create_container_args
from docker.types import Mount

from conftest import specs


@pytest.fixture
def task_factory(tmp_path, monkeypatch):
    monkeypatch.setattr(specs, "__file__", str(tmp_path / "utils" / "task_spec.py"))
    root = tmp_path / "source" / "task"
    root.mkdir(parents=True)

    def load(service, defaults=None):
        (root / "docker-compose.yml").write_text(yaml.safe_dump({
            "services": {"app": {"image": "example", **service}},
            "volumes": {"data": {}},
        }))
        task = specs.load_task("task", {}, default_limits=defaults)
        assert json.loads(json.dumps(task)) == task
        return task["services"]["app"]

    return SimpleNamespace(root=root, load=load)


def docker_arguments(service):
    return _create_container_args({
        "version": "1.45", "image": service["image"],
        **service["limits"], **service["container_options"],
    })


def test_cpu_memory_pid_and_oom_controls_reach_docker(task_factory):
    service = task_factory.load({
        "cpu_quota": 50000, "cpu_period": "100ms", "cpu_shares": 512, "cpuset": "0-2,4",
        "cpu_rt_period": "100ms", "cpu_rt_runtime": "10ms",
        "mem_limit": "64m", "mem_reservation": "32m", "memswap_limit": "128m",
        "mem_swappiness": 50, "pids_limit": -1, "oom_score_adj": -250,
        "oom_kill_disable": True, "shm_size": "16m",
    })
    host = docker_arguments(service)["host_config"]
    expected = {
        "CpuQuota": 50000, "CpuPeriod": 100000, "CpuShares": 512, "CpusetCpus": "0-2,4",
        "CPURealtimePeriod": 100000, "CPURealtimeRuntime": 10000,
        "Memory": 67108864, "MemoryReservation": 33554432, "MemorySwap": 134217728,
        "MemorySwappiness": 50, "PidsLimit": -1, "OomScoreAdj": -250,
        "OomKillDisable": True, "ShmSize": 16777216,
    }
    assert {key: host[key] for key in expected} == expected


def test_capabilities_security_namespaces_and_process_settings(task_factory):
    profile = {"defaultAction": "SCMP_ACT_ALLOW"}
    (task_factory.root / "seccomp.json").write_text(json.dumps(profile))
    service = task_factory.load({
        "cap_add": ["CAP_SYS_PTRACE", "net_admin", "SYS_PTRACE"], "cap_drop": ["ALL"],
        "privileged": False, "read_only": True, "init": True, "tty": True, "stdin_open": True,
        "security_opt": ["no-new-privileges:true", "seccomp=seccomp.json"],
        "sysctls": ["net.ipv4.ip_unprivileged_port_start=0"], "group_add": [1000, "operators"],
        "runtime": "runc", "cgroup": "private", "cgroup_parent": "/owl",
        "userns_mode": "host", "pid": "host", "ipc": "shareable",
    })
    arguments = docker_arguments(service)
    host = arguments["host_config"]
    assert arguments["tty"] is True and arguments["stdin_open"] is True
    expected = {
        "CapAdd": ["SYS_PTRACE", "NET_ADMIN"], "CapDrop": ["ALL"], "ReadonlyRootfs": True,
        "Init": True, "Sysctls": {"net.ipv4.ip_unprivileged_port_start": "0"},
        "GroupAdd": ["1000", "operators"], "Runtime": "runc", "CgroupnsMode": "private",
        "CgroupParent": "/owl", "UsernsMode": "host", "PidMode": "host", "IpcMode": "shareable",
    }
    assert {key: host[key] for key in expected} == expected
    assert host["SecurityOpt"][0] == "no-new-privileges:true"
    assert json.loads(host["SecurityOpt"][1].removeprefix("seccomp=")) == profile
    (task_factory.root / "seccomp.json").write_text('{"defaultAction":"SCMP_ACT_ERRNO"}')
    assert json.loads(service["container_options"]["security_opt"][1].removeprefix("seccomp=")) == profile
    privileged = docker_arguments(task_factory.load({"privileged": True, "uts": "host"}))["host_config"]
    assert privileged["Privileged"] is True and privileged["UTSMode"] == "host"


def test_ulimits_io_and_storage_controls_reach_docker(task_factory):
    service = task_factory.load({
        "ulimits": {"nofile": {"soft": 1024, "hard": 4096}, "core": 0, "memlock": -1},
        "blkio_config": {
            "weight": 300, "weight_device": [{"path": "/dev/sda", "weight": 400}],
            "device_read_bps": [{"path": "/dev/sda", "rate": "1mb"}],
            "device_write_bps": [{"path": "/dev/sda", "rate": 2097152}],
            "device_read_iops": [{"path": "/dev/sda", "rate": 100}],
            "device_write_iops": [{"path": "/dev/sda", "rate": 200}],
        },
        "storage_opt": {"size": "1G"},
    })
    host = docker_arguments(service)["host_config"]
    assert {limit["Name"]: (limit["Soft"], limit["Hard"]) for limit in host["Ulimits"]} == {
        "nofile": (1024, 4096), "core": (0, 0), "memlock": (-1, -1),
    }
    assert host["BlkioWeight"] == 300
    assert host["BlkioWeightDevice"] == [{"Path": "/dev/sda", "Weight": 400}]
    for field, rate in (
        ("ReadBps", 1048576), ("WriteBps", 2097152), ("ReadIOps", 100), ("WriteIOps", 200),
    ):
        assert host["BlkioDevice" + field] == [{"Path": "/dev/sda", "Rate": rate}]
    assert host["StorageOpt"] == {"size": "1G"}


def test_devices_and_gpu_reservations_reach_docker(task_factory):
    service = task_factory.load({
        "devices": ["/dev/null", "/dev/zero:/dev/test-zero:r"],
        "device_cgroup_rules": ["c 1:3 rwm", "b 8:* r"],
        "gpus": [{"driver": "nvidia", "device_ids": ["GPU-abc"], "capabilities": ["utility"]}],
        "deploy": {"resources": {"reservations": {
            "memory": "32m",
            "devices": [{"driver": "example", "capabilities": ["tpu"], "count": 2, "options": {"mode": "shared"}}],
        }}},
    })
    host = docker_arguments(service)["host_config"]
    assert host["Devices"] == [
        {"PathOnHost": "/dev/null", "PathInContainer": "/dev/null", "CgroupPermissions": "rwm"},
        {"PathOnHost": "/dev/zero", "PathInContainer": "/dev/test-zero", "CgroupPermissions": "r"},
    ]
    assert host["DeviceCgroupRules"] == ["c 1:3 rwm", "b 8:* r"]
    assert host["DeviceRequests"] == [
        {"Driver": "example", "Count": 2, "DeviceIDs": [], "Capabilities": [["tpu"]], "Options": {"mode": "shared"}},
        {"Driver": "nvidia", "Count": 0, "DeviceIDs": ["GPU-abc"], "Capabilities": [["utility", "gpu"]], "Options": {}},
    ]
    assert host["MemoryReservation"] == 33554432
    all_gpus = docker_arguments(task_factory.load({"gpus": "all"}))["host_config"]["DeviceRequests"]
    assert all_gpus[0]["Count"] == -1 and all_gpus[0]["Capabilities"] == [["gpu"]]


def test_dns_hosts_logging_and_tmpfs_reach_docker(task_factory):
    service = task_factory.load({
        "hostname": "challenge", "domainname": "example.test", "dns": "1.1.1.1",
        "dns_search": ["example.test"], "dns_opt": ["use-vc", "timeout:2"],
        "extra_hosts": ["db=192.0.2.1", "loopback:[::1]", "host:host-gateway"],
        "logging": {"driver": "json-file", "options": {"max-size": "10m", "max-file": 3}},
        "tmpfs": ["/tmp:size=8m,mode=1777", "/run"],
    })
    arguments = docker_arguments(service)
    assert arguments["hostname"] == "challenge" and arguments["domainname"] == "example.test"
    host = arguments["host_config"]
    assert host["Dns"] == ["1.1.1.1"] and host["DnsSearch"] == ["example.test"]
    assert host["DnsOptions"] == ["use-vc", "timeout:2"]
    assert host["ExtraHosts"] == ["db:192.0.2.1", "loopback:::1", "host:host-gateway"]
    assert host["LogConfig"] == {"Type": "json-file", "Config": {"max-size": "10m", "max-file": "3"}}
    assert host["Tmpfs"] == {"/tmp": "size=8m,mode=1777", "/run": ""}
    multiple = task_factory.load({"extra_hosts": {"db": ["192.0.2.1", "192.0.2.2"]}})
    assert docker_arguments(multiple)["host_config"]["ExtraHosts"] == ["db:192.0.2.1", "db:192.0.2.2"]


def test_mount_options_serialize_to_docker_mounts(task_factory):
    service = task_factory.load({"volumes": [
        "/cache",
        {"type": "volume", "source": "data", "target": "/data", "volume": {"nocopy": True}},
        {"type": "bind", "source": "/srv/task", "target": "/input", "read_only": True,
         "bind": {"propagation": "rprivate", "create_host_path": False}, "consistency": "cached"},
        {"type": "tmpfs", "target": "/scratch", "tmpfs": {"size": "8m", "mode": "0700"}},
    ]})
    mounts = [Mount(**mount) for mount in service["volumes"]]
    assert mounts[0]["Source"] is None and mounts[0]["Target"] == "/cache"
    assert mounts[1]["VolumeOptions"] == {"NoCopy": True}
    assert mounts[2]["BindOptions"] == {"Propagation": "rprivate"} and mounts[2]["ReadOnly"] is True
    assert mounts[2]["Consistency"] == "cached"
    assert mounts[3]["TmpfsOptions"] == {"SizeBytes": 8388608, "Mode": 448}


def test_equal_resource_aliases_are_compared_after_normalization():
    limits = specs.normalize_resources({
        "cpus": "0.5", "mem_limit": "64m", "mem_reservation": "32m", "pids_limit": -1,
        "deploy": {"resources": {
            "limits": {"cpus": 0.50, "memory": 67108864, "pids": "-1"},
            "reservations": {"memory": 33554432},
        }},
    })
    assert limits == {"nano_cpus": 500000000, "mem_limit": 67108864, "mem_reservation": 33554432, "pids_limit": -1}


@pytest.mark.parametrize("service, expected", [
    ({"cpu_quota": 50000}, {"cpu_quota": 50000}),
    ({"cpu_quota": -1}, {"cpu_quota": -1}),
    ({"cpu_period": "200ms"}, {"cpu_period": 200000, "cpu_quota": 50000}),
    ({"cpu_shares": 512}, {"nano_cpus": 250000000, "cpu_shares": 512}),
    ({"cpuset": "0"}, {"nano_cpus": 250000000, "cpuset_cpus": "0"}),
    ({"cpu_count": 2, "cpu_percent": 50}, {"cpu_count": 2, "cpu_percent": 50}),
])
def test_cpu_scheduling_controls_interact_with_defaults(service, expected):
    defaults = {"nano_cpus": 250000000, "mem_limit": 67108864}
    assert specs.normalize_resources(service, defaults) == {**expected, "mem_limit": 67108864}
    assert defaults == {"nano_cpus": 250000000, "mem_limit": 67108864}


@pytest.mark.parametrize("service", [
    {"cap_add": "SYS_PTRACE"}, {"cap_drop": [None]}, {"cap_add": ["SYSS_ADMIN"]},
    {"privileged": "false"}, {"read_only": 1}, {"init": None}, {"tty": "yes"},
    {"security_opt": "seccomp=unconfined"}, {"security_opt": ["seccomp=../outside.json"]},
    {"sysctls": {"x": []}}, {"sysctls": ["kernel.foo"]}, {"group_add": [True]},
    {"group_add": "root"}, {"runtime": ""}, {"cgroup": "shared"},
    {"pid": "service:other"}, {"ipc": "container:unmanaged"}, {"uts": "private"},
    {"uts": "host", "hostname": "conflict"}, {"userns_mode": "private"}, {"isolation": "invalid"},
    {"dns": ["invalid"]}, {"extra_hosts": ["db"]}, {"extra_hosts": {"db": "not-an-ip"}},
    {"logging": {"driver": "json-file", "options": {"x": {}}}}, {"logging": {"max-size": "1m"}},
    {"devices": ["/dev/a:/dev/b:rr"]}, {"devices": ["relative"]}, {"devices": ["/dev/a:b:c:d"]},
    {"device_cgroup_rules": ["c bad rwm"]},
    {"gpus": 2}, {"gpus": [{"count": 0}]}, {"gpus": [{"count": 1, "device_ids": ["0"]}]},
    {"gpus": [{"device_ids": []}]}, {"gpus": [{"count": 1.5}]}, {"gpus": [{"options": {"x": []}}]},
    {"deploy": {"resources": {"reservations": {"devices": [{"count": 1}]}}}},
    {"deploy": {"resources": {"reservations": {"cpus": 0.5}}}},
    {"cpus": True}, {"cpus": "NaN"}, {"cpus": "1e1000"}, {"cpus": 0.001},
    {"cpus": 1, "cpu_quota": 100000}, {"cpus": 1, "cpu_period": 100000},
    {"cpu_shares": 1}, {"cpu_quota": -2}, {"cpu_quota": 0.5}, {"cpu_period": 100},
    {"cpu_period": "0.1us"}, {"cpu_rt_runtime": "2s", "cpu_rt_period": "1s"},
    {"cpu_percent": 101}, {"cpu_count": True}, {"cpu_count": 2, "cpu_quota": 100000},
    {"cpuset": [0, 1]}, {"cpuset": "3-1"}, {"cpuset": "a"},
    {"mem_limit": "1m"}, {"mem_limit": "1.1"}, {"mem_swappiness": 101}, {"mem_reservation": "1m"},
    {"mem_limit": "32m", "memswap_limit": "16m"}, {"memswap_limit": "64m"},
    {"mem_limit": "32m", "mem_reservation": "64m"}, {"pids_limit": 1.5}, {"pids_limit": 0},
    {"memswap_limit": -2}, {"shm_size": False}, {"oom_kill_disable": "yes"}, {"oom_score_adj": -1001},
    {"ulimits": {"bad": 1}}, {"ulimits": {"nofile": {"soft": 2, "hard": 1}}},
    {"ulimits": {"nofile": {"soft": -1, "hard": 1024}}}, {"ulimits": {"core": -2}},
    {"ulimits": {"nofile": {"soft": 1024}}}, {"ulimits": {"nofile": True}},
    {"blkio_config": {"weight": 9}}, {"blkio_config": {"device_read_bps": {"path": "/dev/a", "rate": 1}}},
    {"blkio_config": {"device_read_iops": [{"path": "/dev/a", "rate": "1m"}]}},
    {"blkio_config": {"weight_device": [{"path": "/dev/a", "weight": 1001}]}},
    {"blkio_config": {"device_read_bps": [{"path": "relative", "rate": 1}]}},
    {"blkio_config": {"device_read_bps": [{"path": "/dev/a", "rate": 1}, {"path": "/dev/a", "rate": 2}]}},
    {"storage_opt": []}, {"deploy": []}, {"deploy": {"resources": {"reservations": []}}},
    {"volumes": [{"type": "tmpfs", "source": "data", "target": "/scratch"}]},
    {"volumes": [{"type": "bind", "source": "/a", "target": "/b", "volume": {"nocopy": True}}]},
    {"volumes": [{"type": "bind", "source": "/a", "target": "/b", "bind": {"create_host_path": True}}]},
    {"volumes": [{"type": "tmpfs", "target": "/scratch", "tmpfs": {"mode": "999"}}]},
    {"volumes": ["data:/a", "data:/a/"]}, {"tmpfs": ["/tmp", "/tmp"]}, {"tmpfs": ["/tmp", "/tmp/"]},
    {"volumes": ["data:/tmp"], "tmpfs": "/tmp"}, {"tmpfs": "relative"},
])
def test_invalid_options_are_rejected_during_compilation(task_factory, service):
    with pytest.raises(ValueError):
        task_factory.load(service)
