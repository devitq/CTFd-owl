import os
import re
import shlex
from pathlib import Path

import yaml
from docker.errors import DockerException
from docker.utils import parse_bytes

from .labels_utils import LabelsUtils


SERVICE_FIELDS = {
    "image", "build", "environment", "env_file", "labels", "command", "entrypoint",
    "working_dir", "user", "networks", "restart", "expose", "depends_on",
    "healthcheck", "volumes", "cpus", "mem_limit", "pids_limit", "deploy",
}
VARIABLE = re.compile(r"\$\$|\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-+?])(.*?))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def interpolate(value, environment):
    if isinstance(value, dict):
        return {key: interpolate(item, environment) for key, item in value.items()}
    if isinstance(value, list):
        return [interpolate(item, environment) for item in value]
    if not isinstance(value, str):
        return value

    def replace(match):
        if match.group(0) == "$$":
            return "\0"
        name = match.group(1) or match.group(4)
        operator, fallback = match.group(2), match.group(3) or ""
        present = name in environment and (not (operator or "").startswith(":") or environment[name] != "")
        if operator and operator.endswith("?") and not present:
            raise ValueError(f"Missing environment variable {name}")
        if operator and operator.endswith("-") and not present:
            return fallback
        if operator and operator.endswith("+"):
            return fallback if present else ""
        return str(environment.get(name, ""))

    result = VARIABLE.sub(replace, value)
    if "${" in result:
        raise ValueError("Nested or unsupported environment interpolation")
    return result.replace("\0", "$")


def mapping(value, field):
    if value is None:
        return {}
    if isinstance(value, list):
        result = {}
        for entry in value:
            if not isinstance(entry, str):
                raise ValueError(f"{field} list entries must be strings")
            key, separator, item = entry.partition("=")
            result[key] = item if separator else None
        return result
    if isinstance(value, dict):
        return value
    raise ValueError(f"{field} must be a mapping or list")


def reject_unknown(value, allowed, field):
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be a mapping")
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f"Unsupported {field} fields: {', '.join(sorted(unknown))}")


def source_path(root, value):
    path = (root / value).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Task files must stay within the task directory")
    return path


def duration_ns(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    units = {"ns": 1, "us": 1000, "ms": 1000000, "s": 1000000000, "m": 60000000000, "h": 3600000000000}
    parts = re.findall(r"(\d+(?:\.\d+)?)(ns|us|ms|s|m|h)", str(value))
    if not parts or "".join(number + unit for number, unit in parts) != str(value):
        raise ValueError("Invalid healthcheck duration")
    return int(sum(float(number) * units[unit] for number, unit in parts))


def normalize_healthcheck(value):
    reject_unknown(value, {"test", "interval", "timeout", "start_period", "retries", "disable"}, "healthcheck")
    if value.get("disable"):
        return {"test": ["NONE"]}
    test = value.get("test")
    if isinstance(test, str):
        test = ["CMD-SHELL", test]
    if not isinstance(test, list) or not test or test[0] not in ("CMD", "CMD-SHELL", "NONE"):
        raise ValueError("Invalid healthcheck test")
    result = {"test": test}
    for field in ("interval", "timeout", "start_period"):
        if field in value:
            result[field] = duration_ns(value[field])
            if result[field] != 0 and result[field] < 1000000:
                raise ValueError("Healthcheck durations must be at least 1ms")
    if "retries" in value:
        result["retries"] = int(value["retries"])
        if result["retries"] < 0:
            raise ValueError("Healthcheck retries must be nonnegative")
    return result


def normalize_resources(service, default_limits=None):
    deploy = service.get("deploy") or {}
    reject_unknown(deploy, {"resources"}, "deploy")
    resources = deploy.get("resources") or {}
    reject_unknown(resources, {"limits"}, "deploy.resources")
    limits = resources.get("limits") or {}
    reject_unknown(limits, {"cpus", "memory", "pids"}, "deploy.resources.limits")
    result = dict(default_limits or {})
    for source, target in (("cpus", "nano_cpus"), ("mem_limit", "mem_limit"), ("pids_limit", "pids_limit")):
        alias = {"cpus": "cpus", "mem_limit": "memory", "pids_limit": "pids"}[source]
        value = service.get(source, limits.get(alias))
        if source in service and alias in limits and str(service[source]) != str(limits[alias]):
            raise ValueError(f"Conflicting resource limit: {source}")
        if value is not None:
            if source == "cpus":
                value = int(float(value) * 1000000000)
            elif source == "mem_limit":
                value = parse_bytes(value)
            else:
                value = int(value)
            if value <= 0:
                raise ValueError(f"{source} must be positive")
            result[target] = value
    return result


def default_resource_limits(configs):
    result = {}
    for key, source, target, minimum, message in (
        (
            "docker_default_cpus", "cpus", "nano_cpus", 10000000,
            "Default CPU limit must be a finite number of cores of at least 0.01",
        ),
        (
            "docker_default_memory", "mem_limit", "mem_limit", 6 * 1024 ** 2,
            "Default memory limit must be at least 6 MiB in bytes or a size such as 256m or 1g",
        ),
    ):
        value = configs.get(key)
        if isinstance(value, str):
            value = value.strip()
        if value is None or value == "":
            continue
        try:
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise ValueError()
            normalized = normalize_resources({source: value})[target]
            if not minimum <= normalized <= 2 ** 63 - 1 or normalized != int(normalized):
                raise ValueError()
        except (DockerException, ValueError, TypeError, OverflowError):
            raise ValueError(message) from None
        result[target] = int(normalized)
    return result


def load_task(dirname, flag_environment, redirect_port=80, default_limits=None):
    source = (Path(__file__).resolve().parents[1] / "source").resolve()
    root = source_path(source, dirname)
    raw = yaml.safe_load((root / "docker-compose.yml").read_text())
    reject_unknown(raw, {"version", "services", "networks", "volumes"}, "task")
    environment = dict(os.environ, **flag_environment)
    data = interpolate(raw, environment)
    services = data.get("services")
    if not isinstance(services, dict) or not services:
        raise ValueError("Task must define at least one service")
    networks = normalize_resources_section(data.get("networks") or {}, "networks")
    volumes = normalize_resources_section(data.get("volumes") or {}, "volumes")
    normalized = {}
    for name, service in services.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}", name):
            raise ValueError("Invalid service name")
        reject_unknown(service, SERVICE_FIELDS, f"service {name}")
        if not service.get("image") and not service.get("build"):
            raise ValueError(f"Service {name} requires image or build")
        if service.get("image") is not None and not isinstance(service["image"], str):
            raise ValueError("image must be a string")
        result = {key: service[key] for key in ("image", "working_dir", "user") if key in service}
        for key in ("command", "entrypoint"):
            if key in service and service[key] is not None:
                value = service[key]
                result[key] = shlex.split(value) if isinstance(value, str) else value
                if not isinstance(result[key], list) or not all(isinstance(item, str) for item in result[key]):
                    raise ValueError(f"{key} must be a string or list of strings")
        if service.get("build"):
            build = service["build"]
            if isinstance(build, str):
                build = {"context": build}
            reject_unknown(build, {"context", "dockerfile", "args", "target"}, "build")
            context = source_path(root, build.get("context", "."))
            dockerfile = build.get("dockerfile", "Dockerfile")
            source_path(context, dockerfile)
            result["build"] = dict(build, context=str(context), dockerfile=dockerfile)
            result["build"]["args"] = {
                key: str(value if value is not None else environment.get(key, ""))
                for key, value in mapping(build.get("args"), "build.args").items()
            }
        env = {}
        env_files = service.get("env_file", [])
        if isinstance(env_files, str):
            env_files = [env_files]
        for filename in env_files:
            for line in source_path(root, filename).read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                key, separator, value = line.partition("=")
                if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                    raise ValueError("env_file must contain KEY=value entries")
                if value.startswith(("'", '"')):
                    if len(value) < 2 or value[-1] != value[0]:
                        raise ValueError("Unterminated env_file value")
                    env[key] = value[1:-1] if value[0] == "'" else interpolate(value[1:-1], environment)
                else:
                    env[key] = interpolate(value, environment)
        env.update({
            key: str(value if value is not None else environment.get(key, ""))
            for key, value in mapping(service.get("environment"), "environment").items()
        })
        result["environment"] = env
        result["labels"] = LabelsUtils.parse_kv(service.get("labels"))
        if any(key.startswith("owl.runtime.") for key in result["labels"]):
            raise ValueError("owl.runtime.* labels are reserved")
        metadata = LabelsUtils.parse_owl_metadata(result["labels"])
        if metadata["proxy"]["enabled"]:
            if "owl.proxy.port" in result["labels"] and metadata["proxy"]["port"] is None:
                raise ValueError("Invalid owl.proxy.port")
            port = metadata["proxy"]["port"] or int(redirect_port)
            if not 1 <= port <= 65535:
                raise ValueError("Invalid owl.proxy.port")
            metadata["proxy"]["port"] = port
        result["metadata"] = metadata
        connected = service.get("networks", ["default"])
        if isinstance(connected, list):
            connected = {key: {} for key in connected}
        if not isinstance(connected, dict) or not connected:
            raise ValueError("Service networks must be a nonempty mapping or list")
        result["networks"] = {}
        for network, options in connected.items():
            if network not in networks:
                if network != "default":
                    raise ValueError(f"Undefined network {network}")
                networks[network] = {}
            options = options or {}
            reject_unknown(options, {"aliases"}, "service network")
            aliases = options.get("aliases", [])
            if not isinstance(aliases, list) or not all(isinstance(alias, str) for alias in aliases):
                raise ValueError("Network aliases must be strings")
            result["networks"][network] = {"aliases": aliases}
        if metadata["proxy"]["enabled"] and "net" not in connected:
            raise ValueError(f"Proxied service {name} must join network net")
        if "net" in connected and not networks["net"].get("external"):
            raise ValueError("Network net must be external")
        restart = str(service.get("restart", "no"))
        policy, _, count = restart.partition(":")
        if policy not in ("no", "always", "unless-stopped", "on-failure") or (count and policy != "on-failure"):
            raise ValueError("Unsupported restart policy")
        result["restart_policy"] = {"Name": policy, "MaximumRetryCount": int(count or 0)}
        exposed = {}
        for port in service.get("expose", []):
            value, _, protocol = str(port).partition("/")
            if not value.isdigit() or not 1 <= int(value) <= 65535 or (protocol and protocol not in ("tcp", "udp")):
                raise ValueError("expose must contain individual TCP/UDP ports")
            exposed[f"{value}/{protocol or 'tcp'}"] = {}
        result["ports"] = list(exposed)
        dependencies = service.get("depends_on", {})
        if isinstance(dependencies, list):
            dependencies = {key: {"condition": "service_started"} for key in dependencies}
        result["depends_on"] = {}
        for dependency, options in dependencies.items():
            reject_unknown(options, {"condition"}, "depends_on")
            condition = options.get("condition", "service_started")
            if dependency not in services or condition not in ("service_started", "service_healthy", "service_completed_successfully"):
                raise ValueError("Invalid dependency or dependency condition")
            result["depends_on"][dependency] = condition
        result["volumes"] = normalize_mounts(service.get("volumes", []), volumes)
        result["limits"] = normalize_resources(service, default_limits)
        if "healthcheck" in service:
            result["healthcheck"] = normalize_healthcheck(service["healthcheck"])
        normalized[name] = result
    order = []
    pending = dict(normalized)
    while pending:
        available = [name for name, service in pending.items() if set(service["depends_on"]).issubset(order)]
        if not available:
            raise ValueError("Task dependencies contain a cycle")
        for name in available:
            order.append(name)
            del pending[name]
    return {"services": normalized, "order": order, "networks": networks, "volumes": volumes}


def normalize_resources_section(section, field):
    if not isinstance(section, dict):
        raise ValueError(f"{field} must be a mapping")
    result = {}
    for name, options in section.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", name):
            raise ValueError(f"Invalid {field} name")
        options = dict(options or {})
        reject_unknown(options, {"external", "name", "internal"} if field == "networks" else {"external", "name"}, field)
        external = options.get("external", False)
        if isinstance(external, dict):
            reject_unknown(external, {"name"}, "external")
            options["name"] = external.get("name", name)
            options["external"] = True
        elif not isinstance(external, bool):
            raise ValueError("external must be a boolean or name mapping")
        if options.get("name") and not options.get("external"):
            raise ValueError("Explicit resource names require external: true")
        result[name] = options
    return result


def normalize_mounts(mounts, volumes):
    if not isinstance(mounts, list):
        raise ValueError("volumes must be a list")
    result = []
    for mount in mounts:
        if isinstance(mount, str):
            parts = mount.split(":")
            if len(parts) not in (2, 3) or (len(parts) == 3 and parts[2] not in ("ro", "rw")):
                raise ValueError("Mounts require source:target[:ro|rw]")
            source, target = parts[:2]
            mount = {
                "type": "bind" if source.startswith("/") else "volume",
                "source": source, "target": target, "read_only": len(parts) == 3 and parts[2] == "ro",
            }
        reject_unknown(mount, {"type", "source", "target", "read_only"}, "mount")
        if mount.get("type") not in ("bind", "volume") or not str(mount.get("target", "")).startswith("/"):
            raise ValueError("Invalid mount type or target")
        source = mount.get("source", "")
        if mount["type"] == "bind" and not source.startswith("/"):
            raise ValueError("Bind mounts require absolute paths on the Docker host")
        if mount["type"] == "volume" and source not in volumes:
            raise ValueError(f"Undefined volume {source}")
        if not isinstance(mount.get("read_only", False), bool):
            raise ValueError("read_only must be boolean")
        result.append(mount)
    return result
