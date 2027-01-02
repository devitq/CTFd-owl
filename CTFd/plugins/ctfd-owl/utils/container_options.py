import ipaddress
import json
import re

from .spec_validation import (
    MAX_INT, absolute_path, boolean, byte_size, duration_ns, integer, number,
    reject_unknown, source_path, string_list, string_mapping, text,
)


RESOURCE_FIELDS = {
    "cpus", "cpu_count", "cpu_percent", "cpu_period", "cpu_quota", "cpu_shares",
    "cpu_rt_period", "cpu_rt_runtime", "cpuset", "mem_limit", "mem_reservation",
    "memswap_limit", "mem_swappiness", "pids_limit", "oom_kill_disable",
    "oom_score_adj", "shm_size", "ulimits", "blkio_config", "storage_opt", "deploy",
}
RUNTIME_FIELDS = {
    "cap_add", "cap_drop", "privileged", "read_only", "security_opt", "sysctls",
    "group_add", "devices", "device_cgroup_rules", "gpus", "init", "runtime",
    "cgroup", "cgroup_parent", "userns_mode", "ipc", "pid", "uts", "isolation",
    "hostname", "domainname", "dns", "dns_search", "dns_opt", "extra_hosts",
    "tty", "stdin_open", "logging", "tmpfs",
}
CAPABILITIES = {
    "ALL", "AUDIT_CONTROL", "AUDIT_READ", "AUDIT_WRITE", "BLOCK_SUSPEND", "BPF",
    "CHECKPOINT_RESTORE", "CHOWN", "DAC_OVERRIDE", "DAC_READ_SEARCH", "FOWNER",
    "FSETID", "IPC_LOCK", "IPC_OWNER", "KILL", "LEASE", "LINUX_IMMUTABLE",
    "MAC_ADMIN", "MAC_OVERRIDE", "MKNOD", "NET_ADMIN", "NET_BIND_SERVICE",
    "NET_BROADCAST", "NET_RAW", "PERFMON", "SETFCAP", "SETGID", "SETPCAP",
    "SETUID", "SYS_ADMIN", "SYS_BOOT", "SYS_CHROOT", "SYS_MODULE", "SYS_NICE",
    "SYS_PACCT", "SYS_PTRACE", "SYS_RAWIO", "SYS_RESOURCE", "SYS_TIME",
    "SYS_TTY_CONFIG", "SYSLOG", "WAKE_ALARM",
}
ULIMIT_NAMES = {
    "core", "cpu", "data", "fsize", "locks", "memlock", "msgqueue", "nice",
    "nofile", "nproc", "rss", "rtprio", "rttime", "sigpending", "stack",
}


def deploy_resources(service):
    deploy = service.get("deploy")
    deploy = {} if deploy is None else deploy
    reject_unknown(deploy, {"resources"}, "deploy")
    resources = deploy.get("resources")
    resources = {} if resources is None else resources
    reject_unknown(resources, {"limits", "reservations"}, "deploy.resources")
    limits = resources.get("limits")
    limits = {} if limits is None else limits
    reservations = resources.get("reservations")
    reservations = {} if reservations is None else reservations
    reject_unknown(limits, {"cpus", "memory", "pids"}, "deploy.resources.limits")
    reject_unknown(reservations, {"memory", "devices"}, "deploy.resources.reservations")
    return limits, reservations


def resource_alias(service, source, values, alias, normalize):
    direct, nested = service.get(source), values.get(alias)
    direct = normalize(direct, source) if direct is not None else None
    nested = normalize(nested, source) if nested is not None else None
    if direct is not None and nested is not None and direct != nested:
        raise ValueError(f"Conflicting resource limit: {source}")
    return direct if direct is not None else nested


def nano_cpus(value, field):
    cores = number(value, field)
    if not number("0.01", field) <= cores <= MAX_INT / 1000000000:
        raise ValueError(f"{field} must be at least 0.01 cores and fit a Docker CPU limit")
    return integer(cores * 1000000000, field, 10000000)


def memory_limit(value, field):
    return byte_size(value, field, 6 * 1024 ** 2)


def memory_reservation(value, field):
    result = byte_size(value, field)
    if result and result < 6 * 1024 ** 2:
        raise ValueError(f"{field} must be 0 or at least 6 MiB")
    return result


def pid_limit(value, field):
    result = integer(value, field, -1)
    if result == 0:
        raise ValueError(f"{field} must be positive or -1 for unlimited")
    return result


def microseconds(value, field, minimum=0, maximum=MAX_INT):
    if isinstance(value, str) and re.search(r"[a-zµ]", value):
        value = number(duration_ns(value, field), field) / 1000
    return integer(value, field, minimum, maximum)


def normalize_resources(service, default_limits=None):
    limits, reservations = deploy_resources(service)
    result = dict(default_limits or {})
    explicit_cpus = resource_alias(service, "cpus", limits, "cpus", nano_cpus)
    for source, target, values, alias, normalize in (
        ("cpus", "nano_cpus", limits, "cpus", nano_cpus),
        ("mem_limit", "mem_limit", limits, "memory", memory_limit),
        ("pids_limit", "pids_limit", limits, "pids", pid_limit),
        ("mem_reservation", "mem_reservation", reservations, "memory", memory_reservation),
    ):
        value = resource_alias(service, source, values, alias, normalize)
        if value is not None:
            result[target] = value
    for field, minimum, maximum in (
        ("cpu_shares", 0, 262144), ("cpu_count", 0, MAX_INT), ("cpu_percent", 0, 100),
        ("mem_swappiness", 0, 100), ("oom_score_adj", -1000, 1000),
    ):
        if service.get(field) is not None:
            result[field] = integer(service[field], field, minimum, maximum)
    if result.get("cpu_shares") == 1:
        raise ValueError("cpu_shares must be 0 or between 2 and 262144")
    for field, minimum, maximum in (
        ("cpu_period", 0, 1000000), ("cpu_quota", -1, MAX_INT),
        ("cpu_rt_period", 0, 1000000), ("cpu_rt_runtime", -1, MAX_INT),
    ):
        if service.get(field) is not None:
            result[field] = microseconds(service[field], field, minimum, maximum)
            if field in ("cpu_period", "cpu_quota") and 0 < result[field] < 1000:
                raise ValueError(f"{field} must be 0, an allowed unlimited value, or at least 1000 microseconds")
    if result.get("cpu_rt_period", 0) > 0 and result.get("cpu_rt_runtime", 0) > result["cpu_rt_period"]:
        raise ValueError("cpu_rt_runtime must not exceed cpu_rt_period")
    explicit_quota = service.get("cpu_quota") is not None
    windows_cpu = any(service.get(field) is not None for field in ("cpu_count", "cpu_percent"))
    if explicit_cpus is not None and (explicit_quota or result.get("cpu_period") or windows_cpu):
        raise ValueError("cpus cannot be combined with cpu_quota, cpu_period, cpu_count or cpu_percent")
    if windows_cpu and any(result.get(field) for field in ("cpu_period", "cpu_quota", "cpu_rt_period", "cpu_rt_runtime")):
        raise ValueError("Windows CPU controls cannot be combined with Linux CPU quotas")
    if explicit_quota or windows_cpu:
        result.pop("nano_cpus", None)
    elif result.get("cpu_period") and result.get("nano_cpus"):
        result["cpu_quota"] = integer(
            int(number(result.pop("nano_cpus"), "cpus") * result["cpu_period"] / 1000000000),
            "Default CPU quota", 1000,
        )
    if service.get("cpuset") is not None:
        cpuset = text(service["cpuset"], "cpuset")
        if not re.fullmatch(r"\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*", cpuset):
            raise ValueError("cpuset must contain CPU indices or ranges such as 0-3,5")
        for part in cpuset.split(","):
            bounds = [integer(value, "cpuset", 0, 2 ** 31 - 1) for value in part.split("-")]
            if len(bounds) == 2 and bounds[0] > bounds[1]:
                raise ValueError("cpuset ranges must be ascending")
        result["cpuset_cpus"] = cpuset
    for field in ("memswap_limit", "shm_size"):
        if service.get(field) is not None:
            result[field] = byte_size(service[field], field, -1 if field == "memswap_limit" else 0)
    memory = result.get("mem_limit", 0)
    if memory and result.get("mem_reservation", 0) > memory:
        raise ValueError("mem_reservation must not exceed mem_limit")
    swap = result.get("memswap_limit", 0)
    if swap > 0 and (not memory or swap < memory):
        raise ValueError("A positive memswap_limit requires mem_limit and must be at least mem_limit")
    if "oom_kill_disable" in service:
        result["oom_kill_disable"] = boolean(service["oom_kill_disable"], "oom_kill_disable")
    if "ulimits" in service:
        result["ulimits"] = normalize_ulimits(service["ulimits"])
    if "blkio_config" in service:
        result.update(normalize_blkio(service["blkio_config"]))
    if "storage_opt" in service:
        result["storage_opt"] = string_mapping(service["storage_opt"], "storage_opt")
    return result


def allocated_cpu_cores(limits):
    if limits.get("nano_cpus", 0) > 0:
        return limits["nano_cpus"] / 1000000000
    if limits.get("cpu_quota", 0) > 0:
        return limits["cpu_quota"] / (limits.get("cpu_period") or 100000)
    if limits.get("cpu_count", 0) > 0:
        return limits["cpu_count"]
    return 0


def normalize_ulimits(value):
    reject_unknown(value, ULIMIT_NAMES, "ulimits")
    result = []
    for name, limit in value.items():
        if name.startswith("x-"):
            continue
        if isinstance(limit, dict):
            reject_unknown(limit, {"soft", "hard"}, f"ulimits.{name}")
            if "soft" not in limit or "hard" not in limit:
                raise ValueError(f"ulimits.{name} requires both soft and hard")
            soft = integer(limit["soft"], f"ulimits.{name}.soft", -1)
            hard = integer(limit["hard"], f"ulimits.{name}.hard", -1)
        else:
            soft = hard = integer(limit, f"ulimits.{name}", -1)
        if hard != -1 and (soft == -1 or soft > hard):
            raise ValueError(f"ulimits.{name}.soft must not exceed hard")
        result.append({"Name": name, "Soft": soft, "Hard": hard})
    return result


def normalize_blkio(value):
    fields = {
        "weight": "blkio_weight", "weight_device": "blkio_weight_device",
        "device_read_bps": "device_read_bps", "device_write_bps": "device_write_bps",
        "device_read_iops": "device_read_iops", "device_write_iops": "device_write_iops",
    }
    reject_unknown(value, fields, "blkio_config")
    result = {}
    for field, target in fields.items():
        if field not in value:
            continue
        if field == "weight":
            result[target] = integer(value[field], "blkio_config.weight", 10, 1000)
            continue
        if not isinstance(value[field], list):
            raise ValueError(f"blkio_config.{field} must be a list")
        entries = []
        seen = set()
        setting = "weight" if field == "weight_device" else "rate"
        for entry in value[field]:
            reject_unknown(entry, {"path", setting}, f"blkio_config.{field}")
            path = absolute_path(entry.get("path"), f"blkio_config.{field}.path")
            if path in seen:
                raise ValueError(f"Duplicate blkio device {path}")
            seen.add(path)
            if setting == "weight":
                rate = integer(entry.get(setting), f"blkio_config.{field}.weight", 10, 1000)
            elif field.endswith("_bps"):
                rate = byte_size(entry.get(setting), f"blkio_config.{field}.rate")
            else:
                rate = integer(entry.get(setting), f"blkio_config.{field}.rate")
            entries.append({"Path": path, setting.title(): rate})
        result[target] = entries
    return result


def normalize_device_requests(value, field, gpu=False):
    if gpu and value == "all":
        value = [{"count": "all"}]
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of device requests" + (" or 'all'" if gpu else ""))
    result = []
    for request in value:
        reject_unknown(request, {"driver", "count", "device_ids", "capabilities", "options"}, field)
        if "count" in request and "device_ids" in request:
            raise ValueError(f"{field} count and device_ids are mutually exclusive")
        capabilities = string_list(request.get("capabilities", []), f"{field}.capabilities")
        if gpu and "gpu" not in capabilities:
            capabilities.append("gpu")
        if not capabilities:
            raise ValueError(f"{field} requires capabilities")
        item = {"Capabilities": [capabilities]}
        if "device_ids" in request:
            item["DeviceIDs"] = string_list(request["device_ids"], f"{field}.device_ids")
            if not item["DeviceIDs"]:
                raise ValueError(f"{field}.device_ids must not be empty")
        else:
            count = request.get("count", "all")
            item["Count"] = -1 if count == "all" else integer(count, f"{field}.count", -1)
            if item["Count"] == 0:
                raise ValueError(f"{field}.count must be positive, -1 or 'all'")
        if "driver" in request:
            item["Driver"] = text(request["driver"], f"{field}.driver")
        if "options" in request:
            item["Options"] = string_mapping(request["options"], f"{field}.options")
        result.append(item)
    return result


def normalize_security_options(value, root):
    result = []
    for option in string_list(value, "security_opt"):
        match = re.match(r"([^=:]+)([=:])(.*)", option)
        key, separator, setting = match.groups() if match else (option, "", "")
        if key == "seccomp" and separator and setting != "unconfined":
            try:
                profile = json.loads(setting) if setting.lstrip().startswith("{") else json.loads(source_path(root, setting).read_text())
            except (OSError, ValueError) as error:
                raise ValueError(f"Invalid seccomp profile: {error}") from None
            if not isinstance(profile, dict):
                raise ValueError("A seccomp profile must be a JSON object")
            option = "seccomp=" + json.dumps(profile, separators=(",", ":"))
        result.append(option)
    return result


def normalize_extra_hosts(value):
    if isinstance(value, list):
        pairs = []
        for item in string_list(value, "extra_hosts"):
            name, separator, address = item.partition("=" if "=" in item else ":")
            if not separator:
                raise ValueError("extra_hosts entries require hostname=address")
            pairs.append((name, address))
    elif isinstance(value, dict):
        pairs = [(name, address) for name, addresses in value.items() for address in (addresses if isinstance(addresses, list) else [addresses])]
    else:
        raise ValueError("extra_hosts must be a mapping or list")
    result = []
    for name, address in pairs:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", text(name, "extra_hosts hostname")):
            raise ValueError("Invalid extra_hosts hostname")
        address = text(address, "extra_hosts address")
        if address.startswith("[") and address.endswith("]"):
            address = address[1:-1]
        if address != "host-gateway":
            try:
                address = str(ipaddress.ip_address(address))
            except ValueError:
                raise ValueError("extra_hosts addresses must be IP addresses or host-gateway") from None
        result.append(f"{name}:{address}")
    return result


def normalize_runtime_options(service, root):
    result = {}
    for field in ("privileged", "read_only", "init", "tty", "stdin_open"):
        if field in service:
            result[field] = boolean(service[field], field)
    for field in ("hostname", "domainname", "runtime", "cgroup_parent"):
        if field in service:
            result[field] = text(service[field], field)
    for field in ("cap_add", "cap_drop"):
        if field in service:
            capabilities = [cap.upper().removeprefix("CAP_") for cap in string_list(service[field], field)]
            unknown = set(capabilities) - CAPABILITIES
            if unknown:
                raise ValueError(f"Unknown {field} capabilities: {', '.join(sorted(unknown))}")
            result[field] = list(dict.fromkeys(capabilities))
    if "security_opt" in service:
        result["security_opt"] = normalize_security_options(service["security_opt"], root)
    if "sysctls" in service:
        result["sysctls"] = string_mapping(service["sysctls"], "sysctls", lists=True)
    if "group_add" in service:
        if not isinstance(service["group_add"], list):
            raise ValueError("group_add must be a list")
        result["group_add"] = [
            str(integer(group, "group_add")) if isinstance(group, (int, float, bool)) else text(group, "group_add")
            for group in service["group_add"]
        ]
    for field, target, choices in (
        ("cgroup", "cgroupns", {"host", "private"}),
        ("userns_mode", "userns_mode", {"host"}),
        ("pid", "pid_mode", {"host"}),
        ("ipc", "ipc_mode", {"host", "private", "shareable", "none"}),
        ("uts", "uts_mode", {"host"}),
        ("isolation", "isolation", {"default", "process", "hyperv"}),
    ):
        if field in service:
            value = text(service[field], field)
            if value not in choices:
                raise ValueError(f"{field} must be one of {', '.join(sorted(choices))}")
            result[target] = value
    if service.get("uts") == "host" and any(field in service for field in ("hostname", "domainname")):
        raise ValueError("uts: host cannot be combined with hostname or domainname")
    for field in ("dns", "dns_search", "dns_opt"):
        if field in service:
            result[field] = string_list(service[field], field, scalar=True)
    for address in result.get("dns", []):
        try:
            ipaddress.ip_address(address)
        except ValueError:
            raise ValueError("dns entries must be IP addresses") from None
    if "extra_hosts" in service:
        result["extra_hosts"] = normalize_extra_hosts(service["extra_hosts"])
    if "logging" in service:
        logging = service["logging"]
        reject_unknown(logging, {"driver", "options"}, "logging")
        result["log_config"] = {
            "Type": text(logging["driver"], "logging.driver") if "driver" in logging else "",
            "Config": string_mapping(logging.get("options", {}), "logging.options"),
        }
    if "devices" in service:
        devices = []
        for device in string_list(service["devices"], "devices"):
            parts = device.split(":")
            if len(parts) > 3:
                raise ValueError("devices require source[:target[:rwm]]")
            source = absolute_path(parts[0], "devices source")
            target = absolute_path(parts[1], "devices target") if len(parts) > 1 else source
            permissions = parts[2] if len(parts) == 3 else "rwm"
            if not re.fullmatch(r"[rwm]+", permissions) or len(set(permissions)) != len(permissions):
                raise ValueError("Device permissions must be a combination of r, w and m")
            devices.append(f"{source}:{target}:{permissions}")
        result["devices"] = devices
    if "device_cgroup_rules" in service:
        rules = string_list(service["device_cgroup_rules"], "device_cgroup_rules")
        for rule in rules:
            if not re.fullmatch(r"[acb] (?:\*|\d+):(?:\*|\d+) [rwm]+", rule):
                raise ValueError("Invalid device_cgroup_rules entry")
        result["device_cgroup_rules"] = rules
    _, reservations = deploy_resources(service)
    requests = normalize_device_requests(reservations.get("devices", []), "deploy.resources.reservations.devices")
    if "gpus" in service:
        requests.extend(normalize_device_requests(service["gpus"], "gpus", gpu=True))
    if requests:
        result["device_requests"] = requests
    if "tmpfs" in service:
        tmpfs = {}
        for mount in string_list(service["tmpfs"], "tmpfs", scalar=True):
            target, _, options = mount.partition(":")
            absolute_path(target, "tmpfs target")
            target = target.rstrip("/") or "/"
            if target in tmpfs:
                raise ValueError(f"Duplicate tmpfs target {target}")
            tmpfs[target] = options
        result["tmpfs"] = tmpfs
    return result
