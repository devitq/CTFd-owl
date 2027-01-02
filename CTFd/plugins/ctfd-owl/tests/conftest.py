import importlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


if os.environ.get("CTFD_ROOT"):
    sys.path.insert(0, os.environ["CTFD_ROOT"])
os.environ.setdefault("SECRET_KEY", "owl-test-secret")

import CTFd.plugins
from CTFd import create_app
from CTFd.config import TestingConfig
from CTFd.models import Users, db
from CTFd.utils import set_config


CTFd.plugins.__path__.append(str(Path(__file__).resolve().parents[2]))
owl = importlib.import_module("CTFd.plugins.ctfd-owl")
models = importlib.import_module("CTFd.plugins.ctfd-owl.models")
hosts = importlib.import_module("CTFd.plugins.ctfd-owl.utils.host_utils")
runtime = importlib.import_module("CTFd.plugins.ctfd-owl.utils.runtime")
specs = importlib.import_module("CTFd.plugins.ctfd-owl.utils.task_spec")
docker_client = importlib.import_module("CTFd.plugins.ctfd-owl.utils.docker_client")
frp_utils = importlib.import_module("CTFd.plugins.ctfd-owl.utils.frp_utils")
DBUtils = importlib.import_module("CTFd.plugins.ctfd-owl.utils.db_utils").DBUtils


@pytest.fixture(scope="session")
def application(tmp_path_factory):
    root = tmp_path_factory.mktemp("ctfd")

    class Config(TestingConfig):
        SQLALCHEMY_DATABASE_URI = "sqlite:///" + str(root / "test.db")
        SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"timeout": 30}}
        LOG_FOLDER = str(root / "logs")
        UPLOAD_FOLDER = str(root / "uploads")

    app = create_app(Config)
    with app.app_context():
        owl.load(app)
    return app


@pytest.fixture
def app(application, monkeypatch):
    monkeypatch.delenv("OWL_HOSTS_FILE", raising=False)
    with application.app_context():
        db.session.remove()
        with db.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            db.metadata.drop_all(bind=connection)
            db.metadata.create_all(bind=connection)
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        application.cache.clear()
        set_config("setup", True)
        set_config("user_mode", "users")
        set_config("ctf_theme", "core-beta")
        hosts.initialize_runtime()
        DBUtils.save_all_configs([
            ("instances_max_per_user", "10"),
            ("docker_timeout", "3600"),
            ("docker_max_renew_count", "5"),
        ])
        yield application
        db.session.remove()


@pytest.fixture
def entities(app):
    users = [Users(name=f"player-{i}", email=f"p{i}@example.org", password="test") for i in range(4)]
    users[0].type = "admin"
    db.session.add_all(users)
    challenge = models.DynamicCheckChallenge(
        name="Example", category="web", value=100, type="dynamic_check_docker",
        dirname="tasks/sanity-task", flag_type="dynamic", state="visible",
    )
    db.session.add(challenge)
    db.session.commit()
    return SimpleNamespace(users=[user.id for user in users], challenge=challenge.id)


def host_definition(key="node-a", maximum=8):
    return {
        "key": key,
        "docker_endpoint": f"tcp://{key}:2376",
        "frp_endpoint": f"http://{key}:7400",
        "frp_username": "owl",
        "frp_password_ref": "env:TEST_FRP_PASSWORD",
        "frp_config_ref": "env:TEST_FRP_CONFIG",
        "public_address": f"{key}.example.org",
        "port_min": 20000,
        "port_max": 20003,
        "max_containers": maximum,
    }


def add_host(key="node-a", maximum=8):
    hosts.apply_hosts({"version": 1, "hosts": [host_definition(key, maximum)]})
    host = models.OwlHosts.query.filter_by(key=key).one()
    host.status = "online"
    host.docker_status = "healthy"
    host.proxy_status = "healthy"
    host.checked_at = hosts.utcnow()
    db.session.commit()
    return host.id


@pytest.fixture
def fake_runtime(monkeypatch):
    state = SimpleNamespace(
        containers={}, proxies={}, fail_docker=False, fail_remove=False, fail_frp=False,
        after_create=None, after_proxy=None, events=[], health_status="none", proxy_status="ready",
    )

    class FakeDocker:
        def __init__(self, host, installation_id, guard):
            self.host = host
            self.guard = guard

        def check_connection(self):
            if state.fail_docker:
                raise ConnectionError()

        def close(self):
            pass

        def remove_untracked(self, instances):
            pass

        def ensure_resources(self, instance, task):
            self.guard(instance)

        def get_container(self, instance, service):
            return None

        def ensure_container(self, instance, service, spec, task):
            self.guard(instance)
            state.containers[service.name] = instance.id
            state.events.append(("create", instance.id))
            if state.after_create:
                callback, state.after_create = state.after_create, None
                callback()
            self.guard(instance)
            service.docker_id = "a" * 64
            service.docker_status = "running"
            service.health_status = state.health_status

        def remove_instance(self, instance):
            self.guard(instance, removing=True)
            if state.fail_remove:
                raise ConnectionError()
            state.events.append(("remove", instance.id))
            state.containers = {name: key for name, key in state.containers.items() if key != instance.id}
            for service in instance.services:
                service.docker_status = "missing"

        def discover_legacy(self, instance):
            self.guard(instance)
            for service in instance.services:
                service.docker_id = "b" * 64
                service.docker_status = "running"
                service.health_status = "none"

    class FakeFrp:
        def __init__(self, host, installation_id):
            self.host = host

        def close(self):
            pass

        def reconcile(self, services, guard):
            if state.fail_frp:
                raise ConnectionError()
            guard()
            state.proxies[self.host.id] = {service.id for service in services}
            for service in services:
                service.proxy_status = state.proxy_status
            if state.after_proxy:
                callback, state.after_proxy = state.after_proxy, None
                callback()

    monkeypatch.setattr(runtime, "DockerRuntime", FakeDocker)
    monkeypatch.setattr(runtime, "FrpClient", FakeFrp)
    return state
