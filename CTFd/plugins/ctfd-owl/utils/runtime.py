import datetime
import json
import logging
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

from CTFd.models import Users, db
from CTFd.utils import get_config
from ..models import (
    DynamicCheckChallenge,
    OwlContainers,
    OwlHosts,
    OwlInstances,
    OwlRuntimeState,
    OwlServiceContainers,
    OwlSharedSessions,
)
from .db_utils import DBUtils
from .docker_client import DockerRuntime
from .docker_utils import DockerUtils
from .frp_utils import FrpClient
from .host_utils import allocation_lock, utcnow
from .labels_utils import LabelsUtils
from .task_spec import default_resource_limits, load_task


class LeaseLost(Exception):
    pass


def active_instances():
    return OwlInstances.query.filter_by(desired_state="running")


def check_quotas(user_id, instance_mode, required, configs):
    maximum = configs.get("docker_max_container_count")
    if maximum not in (None, "", "None"):
        allocated = OwlServiceContainers.query.filter_by(removed=False).count()
        if allocated + required > int(maximum):
            raise ValueError("Global container capacity is exhausted")
    if instance_mode == "shared":
        return
    maximum = int(configs.get("instances_max_per_user") or 1)
    if maximum > 0 and active_instances().filter_by(user_id=user_id).count() >= maximum:
        raise ValueError("Maximum instances per user exceeded")
    user = Users.query.filter_by(id=user_id).one()
    if get_config("user_mode") == "teams" and user.team_id:
        members = [member.id for member in Users.query.filter_by(team_id=user.team_id).all()]
        configured = configs.get("instances_max_per_team") or "auto"
        maximum = len(members) if configured == "auto" else int(configured)
        if maximum > 0 and active_instances().filter(OwlInstances.user_id.in_(members)).count() >= maximum:
            raise ValueError("Maximum instances per team exceeded")


def create_instance(user_id, challenge_id, instance_mode, task_ids):
    challenge = DynamicCheckChallenge.query.filter_by(id=challenge_id).one()
    flags = {
        task_id: DockerUtils.resolve_flag(DynamicCheckChallenge.query.filter_by(id=task_id).one(), task_id)
        for task_id, _ in task_ids
    }
    environment = {"FLAG": flags[task_ids[0][0]]}
    environment.update({f"FLAG{index}": flags[task_id] for task_id, index in task_ids})
    configs = DBUtils.get_all_configs()
    spec = load_task(
        challenge.dirname, environment, challenge.redirect_port,
        default_limits=default_resource_limits(configs),
    )
    required = len(spec["services"])
    proxied = [name for name, service in spec["services"].items() if service["metadata"]["proxy"]["enabled"]]
    with allocation_lock() as state:
        if OwlInstances.query.filter(
            (OwlInstances.desired_state == "running") | (OwlInstances.status == "stopping"),
        ).filter_by(user_id=user_id, challenge_id=challenge_id, instance_mode=instance_mode).first():
            raise ValueError("An instance already exists for this challenge")
        check_quotas(user_id, instance_mode, required, configs)
        hosts = OwlHosts.query.filter_by(status="online", docker_status="healthy", proxy_status="healthy").filter(
            OwlHosts.checked_at >= utcnow() - datetime.timedelta(seconds=60),
        ).order_by(OwlHosts.id).all()
        hosts = [host for host in hosts if host.id > state.cursor] + [host for host in hosts if host.id <= state.cursor]
        selected = None
        ports = []
        for host in hosts:
            allocated = OwlServiceContainers.query.filter_by(host_id=host.id, removed=False).all()
            if host.max_containers is not None and len(allocated) + required > host.max_containers:
                continue
            used = {row.port for row in allocated if row.port is not None}
            available = [port for port in range(host.port_min, host.port_max + 1) if port not in used]
            if len(available) < len(proxied):
                continue
            selected = host
            ports = secrets.SystemRandom().sample(available, len(proxied))
            break
        if selected is None:
            raise ValueError(f"No healthy host has capacity for {required} containers and {len(proxied)} public ports")
        instance = OwlInstances(
            id=uuid.uuid4().hex, host_id=selected.id, generation=selected.generation,
            user_id=user_id, challenge_id=challenge_id, instance_mode=instance_mode,
            spec=json.dumps(spec),
        )
        db.session.add(instance)
        db.session.flush()
        port_map = dict(zip(proxied, ports))
        services = {}
        for name, service_spec in spec["services"].items():
            service = OwlServiceContainers(
                instance_id=instance.id, host_id=selected.id, service_name=name,
                name=f"owl-{instance.id}-{name[:16]}-{sha256(name.encode()).hexdigest()[:8]}",
                port=port_map.get(name),
                target_port=service_spec["metadata"]["proxy"].get("port"),
                limits=json.dumps(service_spec["limits"]),
                proxy_status="pending" if name in port_map else "disabled",
            )
            db.session.add(service)
            db.session.flush()
            services[name] = service
        visible = proxied or [spec["order"][0]]
        for task_id, _ in task_ids:
            for name in visible:
                service = services[name]
                db.session.add(OwlContainers(
                    user_id=user_id, challenge_id=task_id, flag=flags[task_id],
                    docker_id=instance.id, instance_id=instance.id, service_id=service.id,
                    port=service.port or 0, name=service.name,
                    instance_mode=instance_mode,
                    labels=LabelsUtils.dumps_labels(spec["services"][name]["metadata"]),
                    start_time=utcnow(),
                ))
        state.cursor = selected.id
        return instance.id


def stop_instances(user_id=None, challenge_id=None, instance_ids=None):
    with allocation_lock():
        query = active_instances()
        if instance_ids is not None:
            query = query.filter(OwlInstances.id.in_(instance_ids))
        else:
            query = query.filter_by(user_id=user_id)
            if challenge_id is not None:
                ids = db.session.query(OwlContainers.instance_id).filter_by(challenge_id=challenge_id)
                query = query.filter(OwlInstances.id.in_(ids))
        for instance in query.all():
            instance.desired_state = "absent"
            instance.status = "stopping"
            for service in instance.services:
                if service.port:
                    service.proxy_status = "removing"


def claim_host(host_id):
    now = utcnow()
    token = uuid.uuid4().hex
    updated = OwlHosts.query.filter_by(id=host_id).filter(
        (OwlHosts.lease_until.is_(None)) | (OwlHosts.lease_until <= now),
        (OwlHosts.retry_at.is_(None)) | (OwlHosts.retry_at <= now),
    ).update({
        OwlHosts.lease_token: token,
        OwlHosts.lease_until: now + datetime.timedelta(seconds=180),
    }, synchronize_session=False)
    db.session.commit()
    return token if updated else None


def service_ready(service):
    return (
        service.docker_status == "running" and service.health_status in ("none", "healthy")
    ) or service.health_status == "completed"


def reconcile_instance(docker_runtime, instance, guard):
    if instance.legacy_project:
        docker_runtime.discover_legacy(instance)
    if instance.desired_state == "absent":
        docker_runtime.remove_instance(instance)
        return True
    guard(instance)
    if instance.legacy_project:
        return False
    task = json.loads(instance.spec)
    if instance.status == "pending":
        instance.status = "starting"
    docker_runtime.ensure_resources(instance, task)
    services = {service.service_name: service for service in instance.services}
    for name in task["order"]:
        guard(instance)
        service_spec = task["services"][name]
        ready = True
        for dependency, condition in service_spec["depends_on"].items():
            service = services[dependency]
            if condition == "service_healthy":
                ready &= service.docker_status == "running" and service.health_status == "healthy"
            elif condition == "service_completed_successfully":
                ready &= service.health_status == "completed"
            else:
                ready &= service.docker_status == "running"
        if ready:
            docker_runtime.ensure_container(instance, services[name], service_spec, task)
        else:
            container = docker_runtime.get_container(instance, services[name])
            if container:
                docker_runtime.observe(services[name], container)
    guard(instance)
    return False


def reconcile_host(host_id):
    token = claim_host(host_id)
    if token is None:
        return
    host = OwlHosts.query.filter_by(id=host_id).one()
    generation = host.generation
    installation_id = OwlRuntimeState.query.filter_by(id=1).one().installation_id
    docker_runtime = None
    frp = None
    removed_instances = set()
    errors = []
    docker_complete = False
    frp_complete = False

    def guard(instance=None, removing=False):
        now = utcnow()
        with db.session.no_autoflush:
            updated = OwlHosts.query.filter_by(id=host_id, lease_token=token, generation=generation).filter(
                OwlHosts.lease_until > now,
            ).update({OwlHosts.lease_until: now + datetime.timedelta(seconds=180)}, synchronize_session=False)
        if not updated:
            db.session.rollback()
            raise LeaseLost()
        db.session.commit()
        if instance:
            db.session.refresh(instance)
            if not removing and (instance.desired_state != "running" or instance.generation != generation):
                raise LeaseLost()

    try:
        guard()
        instances = OwlInstances.query.filter_by(host_id=host_id).filter(OwlInstances.status != "stopped").all()
        try:
            docker_runtime = DockerRuntime(host, installation_id, guard)
            docker_runtime.check_connection()
            guard()
            host.docker_status = "healthy"
            guard()
            docker_runtime.remove_untracked(instances)
            docker_complete = True
            for instance in instances:
                try:
                    if reconcile_instance(docker_runtime, instance, guard):
                        removed_instances.add(instance.id)
                except LeaseLost:
                    raise
                except Exception as error:
                    db.session.rollback()
                    guard()
                    docker_complete = False
                    instance.last_error = f"Docker reconciliation failed ({type(error).__name__})"
                    errors.append(instance.last_error)
                    for service in instance.services:
                        if instance.desired_state == "absent" and service.docker_status == "missing":
                            continue
                        service.docker_status = "unknown"
                        service.health_status = "unknown"
                    if instance.status in ("pending", "starting") and isinstance(error, (ValueError, RuntimeError)):
                        instance.desired_state = "absent"
                        instance.status = "failed"
                        if instance.instance_mode == "shared":
                            OwlSharedSessions.query.filter_by(challenge_id=instance.challenge_id).delete()
                    guard()
        except LeaseLost:
            raise
        except Exception as error:
            db.session.rollback()
            guard()
            errors.append(f"Docker reconciliation failed ({type(error).__name__})")
            host.docker_status = "unknown"
            for service in OwlServiceContainers.query.filter_by(host_id=host_id, removed=False):
                service.docker_status = "unknown"
                service.health_status = "unknown"
            guard()
        guard()
        running = OwlInstances.query.filter_by(host_id=host_id, desired_state="running", generation=generation).all()
        proxies = [
            service for instance in running for service in instance.services
            if service.port and (service_ready(service) or (service.docker_status == "unknown" and service.docker_id))
        ]
        for instance in instances:
            for service in instance.services:
                if service.port and service not in proxies:
                    if instance.desired_state == "running":
                        service.proxy_status = "pending"
                    elif service.proxy_status != "removed":
                        service.proxy_status = "removing"
        try:
            frp = FrpClient(host, installation_id)
            frp.reconcile(proxies, guard)
            guard()
            host.proxy_status = "healthy" if all(service.proxy_status == "ready" for service in proxies) else "degraded"
            frp_complete = True
        except LeaseLost:
            raise
        except Exception as error:
            db.session.rollback()
            guard()
            errors.append(f"FRP reconciliation failed ({type(error).__name__})")
            host.proxy_status = "unknown"
            host.config_digest = None
            for service in OwlServiceContainers.query.filter_by(host_id=host_id, removed=False):
                if service.port:
                    service.proxy_status = "unknown"
            guard()
        for instance in instances:
            db.session.refresh(instance)
            if instance.desired_state == "absent":
                proxies_removed = frp_complete and not any(service in proxies for service in instance.services)
                if frp_complete:
                    for service in instance.services:
                        service.proxy_status = (
                            ("removing" if service in proxies else "removed") if service.port else "disabled"
                        )
                if instance.id in removed_instances and proxies_removed:
                    instance.status = "stopped"
                    instance.spec = "{}"
                    if instance.instance_mode == "shared" and not OwlInstances.query.filter(
                        OwlInstances.id != instance.id,
                        OwlInstances.challenge_id == instance.challenge_id,
                        (OwlInstances.desired_state == "running") | (OwlInstances.status == "stopping"),
                    ).first():
                        OwlSharedSessions.query.filter_by(challenge_id=instance.challenge_id).delete(synchronize_session=False)
                    OwlContainers.query.filter_by(instance_id=instance.id).delete(synchronize_session=False)
                    for service in instance.services:
                        service.removed = True
                        service.port = None
                        service.proxy_status = "disabled"
                continue
            ready = bool(instance.services) and all(
                service_ready(service) and service.proxy_status in ("ready", "disabled")
                for service in instance.services
            )
            if ready:
                if instance.status in ("pending", "starting"):
                    OwlContainers.query.filter_by(instance_id=instance.id).update({OwlContainers.start_time: utcnow()})
                instance.status = "running"
                instance.last_error = None
            elif instance.status not in ("pending", "starting"):
                instance.status = "degraded"
            if instance.status in ("pending", "starting") and instance.created_at < utcnow() - datetime.timedelta(minutes=10):
                instance.desired_state = "absent"
                instance.status = "failed"
                instance.last_error = "Deployment did not become ready within 10 minutes"
                if instance.instance_mode == "shared":
                    OwlSharedSessions.query.filter_by(challenge_id=instance.challenge_id).delete()
        host.checked_at = utcnow()
        host.last_error = "; ".join(dict.fromkeys(errors))[:255] if errors else None
        host.failures = host.failures + 1 if errors else 0
        host.retry_at = utcnow() + datetime.timedelta(seconds=min(60, 2 ** min(host.failures, 6))) if errors else None
        if host.status == "recovering" and docker_complete and frp_complete and host.proxy_status == "healthy":
            host.status = "online"
        guard()
        if errors:
            logging.getLogger("owl").warning("Host %s: %s", host.key, host.last_error)
    except LeaseLost:
        db.session.rollback()
    except Exception as error:
        db.session.rollback()
        host = OwlHosts.query.filter_by(id=host_id, lease_token=token, generation=generation).first()
        if host:
            message = f"Reconciliation failed ({type(error).__name__})"
            host.last_error = message
            host.checked_at = utcnow()
            host.failures += 1
            host.retry_at = utcnow() + datetime.timedelta(seconds=min(60, 2 ** min(host.failures, 6)))
            host.docker_status = "unknown"
            host.proxy_status = "unknown"
            for instance in active_instances().filter_by(host_id=host_id):
                instance.last_error = message
                if instance.status == "running":
                    instance.status = "degraded"
            db.session.commit()
            logging.getLogger("owl").warning("Host %s: %s", host.key, message)
    finally:
        if docker_runtime:
            docker_runtime.close()
        if frp:
            frp.close()
        db.session.rollback()
        OwlHosts.query.filter_by(id=host_id, lease_token=token).update({
            OwlHosts.lease_token: None, OwlHosts.lease_until: None,
        }, synchronize_session=False)
        db.session.commit()


def reconcile_all(app, pending_only=False):
    with app.app_context():
        query = db.session.query(OwlHosts.id)
        if pending_only:
            query = query.filter(OwlHosts.id.in_(
                db.session.query(OwlInstances.host_id).filter(
                    OwlInstances.status.in_(("pending", "starting", "stopping")),
                ),
            ))
        ids = [host_id for host_id, in query.all()]
    if not ids:
        return

    def reconcile(host_id):
        with app.app_context():
            reconcile_host(host_id)

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(reconcile, ids))
