import datetime
import ipaddress
import json
import os
import re
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from sqlalchemy.exc import IntegrityError

from CTFd.models import db
from ..models import (
    OwlContainers,
    OwlHosts,
    OwlInstances,
    OwlRuntimeState,
    OwlServiceContainers,
    OwlSharedSessions,
)
from .container_options import allocated_cpu_cores


HOST_FIELDS = (
    "key", "name", "docker_endpoint", "docker_tls_ca", "docker_tls_cert",
    "docker_tls_key", "frp_endpoint", "frp_username", "frp_password_ref",
    "frp_config_ref", "frp_ca_file", "public_address", "proxy_network",
    "port_min", "port_max", "max_containers",
)
REQUIRED_FIELDS = (
    "key", "name", "docker_endpoint", "frp_endpoint", "frp_username",
    "frp_password_ref", "frp_config_ref", "public_address", "proxy_network",
)
IDENTITY_FIELDS = ("docker_endpoint", "frp_endpoint", "proxy_network")


def utcnow():
    return datetime.datetime.utcnow()


@contextmanager
def allocation_lock():
    try:
        db.session.query(OwlRuntimeState).filter_by(id=1).update(
            {OwlRuntimeState.revision: OwlRuntimeState.revision + 1}
        )
        db.session.expire_all()
        yield db.session.query(OwlRuntimeState).filter_by(id=1).one()
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def resolve_secret(reference):
    kind, separator, value = reference.partition(":")
    if not separator or not value:
        raise ValueError("A secret reference must use env:NAME or file:/absolute/path")
    if kind == "env":
        result = os.environ.get(value)
    elif kind == "file" and Path(value).is_absolute():
        result = Path(value).read_text().rstrip("\r\n")
    elif reference == "legacy:frpc_config_template":
        from .db_utils import DBUtils
        result = DBUtils.get_all_configs().get("frpc_config_template")
    else:
        raise ValueError("Unsupported secret reference")
    if not result:
        raise ValueError("A configured secret is unavailable")
    return result


def host_config(host):
    return {field: getattr(host, field) for field in HOST_FIELDS}


def validate_host(data, existing=None):
    if not isinstance(data, dict):
        raise ValueError("Each host must be an object")
    unknown = set(data) - set(HOST_FIELDS)
    if unknown:
        raise ValueError("Unknown host fields: " + ", ".join(sorted(unknown)))
    result = {
        "name": data.get("key"),
        "proxy_network": "ctfd_frp_containers",
        "port_min": 20000,
        "port_max": 20099,
        "max_containers": None,
    }
    if existing is not None:
        result.update(host_config(existing))
    result.update(data)
    for field in REQUIRED_FIELDS:
        if not isinstance(result.get(field), str) or not result[field].strip():
            raise ValueError(f"{field} is required")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", result["key"]):
        raise ValueError("Host key must contain lowercase letters, digits, underscores or hyphens")
    if existing is not None and result["key"] != existing.key:
        raise ValueError("Host keys cannot be changed")
    for field, schemes in (
        ("docker_endpoint", {"unix", "tcp", "http", "https"}),
        ("frp_endpoint", {"http", "https"}),
    ):
        endpoint = urlsplit(result[field])
        if endpoint.scheme not in schemes or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
            raise ValueError(f"Invalid {field}")
        if endpoint.scheme == "unix":
            if not endpoint.path.startswith("/"):
                raise ValueError("Docker socket must be an absolute path")
        elif not endpoint.hostname:
            raise ValueError(f"Invalid {field}")
    result["frp_endpoint"] = result["frp_endpoint"].rstrip("/")
    try:
        ipaddress.ip_address(result["public_address"])
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", result["public_address"]):
            raise ValueError("public_address must be a hostname or IP address")
    for field in ("port_min", "port_max", "max_containers"):
        value = result.get(field)
        if field == "max_containers" and value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{field} must be an integer")
    if not 1 <= result["port_min"] <= result["port_max"] <= 65535:
        raise ValueError("Invalid public port range")
    if result["max_containers"] is not None and result["max_containers"] < 0:
        raise ValueError("max_containers must be nonnegative or null")
    for field in ("frp_password_ref", "frp_config_ref"):
        if result[field] == "legacy:frpc_config_template" and existing is not None:
            continue
        if not re.fullmatch(r"(env:[A-Za-z_][A-Za-z0-9_]*|file:/.+)", result[field]):
            raise ValueError(f"{field} must use env:NAME or file:/absolute/path")
    for field in HOST_FIELDS:
        value = result.get(field)
        if value is not None and field not in ("port_min", "port_max", "max_containers"):
            maximum = OwlHosts.__table__.c[field].type.length
            if not isinstance(value, str) or not value or len(value) > maximum:
                raise ValueError(f"Invalid {field}")
    if bool(result.get("docker_tls_cert")) != bool(result.get("docker_tls_key")):
        raise ValueError("Docker TLS certificate and key must be configured together")
    return result


def parse_host_document(document):
    if isinstance(document, str):
        document = yaml.safe_load(document)
    if not isinstance(document, dict) or set(document) != {"version", "hosts"}:
        raise ValueError("Expected version and hosts fields")
    if type(document["version"]) is not int or document["version"] != 1:
        raise ValueError("Unsupported hosts configuration version")
    if not isinstance(document["hosts"], list):
        raise ValueError("hosts must be a list")
    keys = [item.get("key") if isinstance(item, dict) else None for item in document["hosts"]]
    if any(not isinstance(key, str) for key in keys) or len(keys) != len(set(keys)):
        raise ValueError("Host keys must be present and unique")
    return document["hosts"]


def apply_hosts(document, validate_only=False):
    definitions = parse_host_document(document)
    with allocation_lock():
        updates = []
        for definition in definitions:
            host = OwlHosts.query.filter_by(key=definition["key"]).first()
            values = validate_host(definition, host)
            if host:
                occupied = OwlServiceContainers.query.filter_by(host_id=host.id, removed=False).count()
                if occupied and any(values[field] != getattr(host, field) for field in IDENTITY_FIELDS):
                    raise ValueError("Drain the host before changing its Docker endpoint, FRP endpoint or network")
                if host.lease_until and host.lease_until > utcnow() and values != host_config(host):
                    raise ValueError("Host reconciliation is in progress; retry the configuration update")
                ports = OwlServiceContainers.query.filter_by(host_id=host.id, removed=False).all()
                if any(c.port and not values["port_min"] <= c.port <= values["port_max"] for c in ports):
                    raise ValueError("The port range must include existing reservations")
            updates.append((host, values))
        existing = {
            host.key: host_config(host) for host in OwlHosts.query.all()
            if host.key not in {values["key"] for _, values in updates}
        }
        definitions = list(existing.values()) + [values for _, values in updates]
        for field in ("docker_endpoint", "frp_endpoint"):
            endpoints = [values[field] for values in definitions]
            if len(endpoints) != len(set(endpoints)):
                raise ValueError(f"Each host requires its own {field}")
        if validate_only:
            return [values for _, values in updates]
        result = []
        for host, values in updates:
            if host is None:
                host = OwlHosts(**values)
                db.session.add(host)
            elif values != host_config(host):
                for field, value in values.items():
                    setattr(host, field, value)
                host.config_digest = None
                host.docker_status = "unknown"
                host.proxy_status = "unknown"
                host.retry_at = None
            result.append(values["key"])
        return result


def serialize_host(host, include_containers=False):
    data = host_config(host)
    services = OwlServiceContainers.query.filter_by(host_id=host.id, removed=False).all()
    limits = [json.loads(service.limits) for service in services]
    cpu_limits = [allocated_cpu_cores(limit) for limit in limits]
    data.update(
        status=host.status,
        docker_status=host.docker_status,
        proxy_status=host.proxy_status,
        allocated_containers=len(services),
        running_containers=sum(c.docker_status == "running" for c in services),
        allocated_cpus=sum(cpu_limits),
        allocated_memory_bytes=sum(limit.get("mem_limit") or 0 for limit in limits),
        cpu_limit_missing_count=sum(not limit for limit in cpu_limits),
        memory_limit_missing_count=sum(not limit.get("mem_limit") for limit in limits),
        last_error=host.last_error,
        checked_at=host.checked_at.isoformat() + "Z" if host.checked_at else None,
    )
    if include_containers:
        instances = {instance.id: instance for instance in OwlInstances.query.filter_by(host_id=host.id).all()}
        data["containers"] = [
            {
                "id": service.id,
                "instance_id": service.instance_id,
                "challenge_id": instances[service.instance_id].challenge_id,
                "host": host.key,
                "name": service.name,
                "docker_id": service.docker_id,
                "status": instances[service.instance_id].status,
                "docker_status": service.docker_status,
                "health_status": service.health_status,
                "proxy_status": service.proxy_status,
                "resource_limits": json.loads(service.limits),
                "public_address": host.public_address,
                "port": service.port,
            }
            for service in services
        ]
    return data


def set_host_status(key, status):
    if status not in ("offline", "online"):
        raise ValueError("Status must be offline or online")
    with allocation_lock():
        host = OwlHosts.query.filter_by(key=key).first_or_404()
        if status == "offline":
            host.status = "offline"
            host.generation += 1
            instances = OwlInstances.query.filter_by(host_id=host.id, desired_state="running").all()
            for instance in instances:
                instance.desired_state = "absent"
                instance.status = "orphaned"
                if instance.instance_mode == "shared":
                    OwlSharedSessions.query.filter_by(challenge_id=instance.challenge_id).delete()
        elif host.status != "online":
            host.status = "recovering"
        host.retry_at = None
        host.config_digest = None


def delete_host(key):
    with allocation_lock():
        host = OwlHosts.query.filter_by(key=key).first_or_404()
        if host.status != "offline" or (host.lease_until and host.lease_until > utcnow()):
            raise ValueError("The host must be offline and reconciliation must have finished")
        if OwlInstances.query.filter_by(host_id=host.id).filter(OwlInstances.status != "stopped").count():
            raise ValueError("Host cleanup is still pending")
        ids = [row.id for row in OwlInstances.query.filter_by(host_id=host.id).all()]
        if ids:
            if host.docker_status != "healthy" or host.proxy_status != "healthy":
                raise ValueError("Reconcile host cleanup successfully before deleting its records")
            OwlContainers.query.filter(OwlContainers.instance_id.in_(ids)).delete(synchronize_session=False)
            OwlServiceContainers.query.filter_by(host_id=host.id).delete()
            OwlInstances.query.filter_by(host_id=host.id).delete()
        db.session.delete(host)


def initialize_runtime():
    from .db_utils import DBUtils
    if OwlRuntimeState.query.filter_by(id=1).first() is None:
        try:
            db.session.add(OwlRuntimeState(id=1, installation_id=uuid.uuid4().hex))
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
    for field in ("instance_id", "service_id"):
        DBUtils._ensure_column(OwlContainers.__table__, field)
    with allocation_lock() as state:
        if state.schema_version < 1:
            migrate_legacy_instances()
            state.schema_version = 1
    path = os.environ.get("OWL_HOSTS_FILE")
    if path:
        apply_hosts(Path(path).read_text())


def migrate_legacy_instances():
    from .db_utils import DBUtils
    from .docker_utils import DockerUtils
    configs = DBUtils.get_all_configs()
    rows = OwlContainers.query.filter_by(instance_id=None).all()
    if not rows and not configs.get("docker_api_url"):
        return
    host = OwlHosts.query.filter_by(key="legacy").first()
    if host is None:
        host = OwlHosts(
            key="legacy", name="Legacy host",
            docker_endpoint=configs.get("docker_api_url") or "unix:///var/run/docker.sock",
            frp_endpoint="http://{}:{}".format(
                configs.get("frpc_direct_ip_address") or "frpc", configs.get("frpc_port") or "7400",
            ),
            frp_username=os.environ.get("OWL_FRP_API_USERNAME", "owl"),
            frp_password_ref="env:OWL_FRP_API_PASSWORD",
            frp_config_ref="legacy:frpc_config_template",
            public_address=configs.get("frp_direct_ip_address") or "localhost",
            port_min=int(configs.get("frp_direct_port_minimum") or 20000),
            port_max=int(configs.get("frp_direct_port_maximum") or 20099),
            max_containers=None if configs.get("docker_max_container_count") in (None, "", "None") else int(configs["docker_max_container_count"]),
        )
        db.session.add(host)
        db.session.flush()
    groups = {}
    for row in rows:
        groups.setdefault((row.instance_mode, row.user_id, row.docker_id), []).append(row)
    for group in groups.values():
        anchor = min(group, key=lambda row: row.challenge_id)
        project, _ = DockerUtils.get_instance_basename(anchor.user_id, anchor.challenge_id)
        instance = OwlInstances(
            id=uuid.uuid4().hex, host_id=host.id, user_id=anchor.user_id,
            challenge_id=anchor.challenge_id, instance_mode=anchor.instance_mode,
            generation=host.generation, legacy_project=project, status="pending",
        )
        db.session.add(instance)
        db.session.flush()
        services = {}
        for row in group:
            if row.name not in services:
                from .labels_utils import LabelsUtils
                metadata = LabelsUtils.loads_labels(row.labels)
                service = OwlServiceContainers(
                    instance_id=instance.id, host_id=host.id, service_name=row.name,
                    name=row.name, port=row.port or None,
                    target_port=(metadata.get("proxy") or {}).get("port") or row.challenge.redirect_port,
                    proxy_status="pending" if row.port else "disabled",
                )
                db.session.add(service)
                db.session.flush()
                services[row.name] = service
            row.instance_id = instance.id
            row.service_id = services[row.name].id
            row.docker_id = instance.id
