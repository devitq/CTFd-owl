import datetime
import json

from CTFd.models import db, Challenges


class DynamicCheckChallenge(Challenges):
    __mapper_args__ = {"polymorphic_identity": "dynamic_check_docker"}
    id = db.Column(None, db.ForeignKey("challenges.id",
                                       ondelete="CASCADE"), primary_key=True)

    # deployments settings
    deployment = db.Column(db.String(32))
    dirname = db.Column(db.String(80))
    flag_type = db.Column(db.Text, default="dynamic")

    initial = db.Column(db.Integer, default=0)
    minimum = db.Column(db.Integer, default=0)
    decay = db.Column(db.Integer, default=0)

    # frp settings
    redirect_type = db.Column(db.Text, default="DIRECT")
    redirect_port = db.Column(db.Integer, default=80)
    instance_mode = db.Column(db.String(32), nullable=False, default="personal")

    def __init__(self, *args, **kwargs):
        super(DynamicCheckChallenge, self).__init__(**kwargs)
        self.initial = kwargs["value"]


class SharedDynamicCheckChallenge(DynamicCheckChallenge):
    __mapper_args__ = {"polymorphic_identity": "dynamic_check_docker_shared"}

    def __init__(self, *args, **kwargs):
        super(SharedDynamicCheckChallenge, self).__init__(**kwargs)
        self.instance_mode = "shared"


class MultiDynamicCheckChallenge(DynamicCheckChallenge):
    """A dynamic docker challenge whose single container backs several linked tasks.

    One "group" is anchored by a parent challenge (``parent_id is None``) that owns
    the deployment settings (``dirname``, compose, timing). Each task in the group
    (parent included) consumes its own dynamic flag, addressed by ``flag_index``:
    the container is launched once with ``FLAG1..FLAGN`` env vars and every task
    accepts the flag matching its ``flag_index``.

    """

    __mapper_args__ = {"polymorphic_identity": "dynamic_check_docker_multi"}

    # NULL for the group anchor (parent); the parent's challenge id for child tasks.
    parent_id = db.Column(db.Integer, nullable=True)
    # 1-based index of the flag this task consumes (FLAG<flag_index>).
    flag_index = db.Column(db.Integer, default=1)
    # Number of tasks in the group. Only meaningful on the parent; used at create time.
    flag_count = db.Column(db.Integer, default=1)


class OwlConfigs(db.Model):
    key = db.Column(db.String(length=128), primary_key=True)
    value = db.Column(db.Text)

    def __init__(self, key, value):
        self.key = key
        self.value = value


class OwlContainers(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), default="")
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    challenge_id = db.Column(db.Integer, db.ForeignKey("challenges.id"))
    docker_id = db.Column(db.String(32))
    ip = db.Column(db.String(32))
    port = db.Column(db.Integer)
    start_time = db.Column(db.DateTime, nullable=False, default=datetime.datetime.now(datetime.timezone.utc))
    renew_count = db.Column(db.Integer, nullable=False, default=0)
    flag = db.Column(db.String(128), nullable=False)
    instance_mode = db.Column(db.String(32), nullable=False, default="personal")
    idle_since = db.Column(db.DateTime, nullable=True)
    instance_id = db.Column(db.String(32), db.ForeignKey("owl_instances.id"), nullable=True)
    service_id = db.Column(db.Integer, db.ForeignKey("owl_service_containers.id"), nullable=True)
    instance = db.relationship("OwlInstances", lazy="select")
    service = db.relationship("OwlServiceContainers", lazy="select")

    # Extra owl.label.* values for forward-compatible UI/logic (stored as JSON string).
    # Kept as VARCHAR for portable defaults across SQLite/MySQL/Postgres.
    labels = db.Column(db.String(2048), default="{}")

    # Relationships
    user = db.relationship("Users", foreign_keys="OwlContainers.user_id", lazy="select")
    challenge = db.relationship(
        "Challenges", foreign_keys="OwlContainers.challenge_id", lazy="select"
    )

    def __init__(self, *args, **kwargs):
        super(OwlContainers, self).__init__(**kwargs)

    @property
    def public_address(self):
        return self.instance.host.public_address if self.instance else ""

    @property
    def status(self):
        return self.instance.status if self.instance else "pending"

    @property
    def docker_status(self):
        return self.service.docker_status if self.service else "unknown"

    @property
    def health_status(self):
        return self.service.health_status if self.service else "unknown"

    @property
    def proxy_status(self):
        return self.service.proxy_status if self.service else "unknown"

    @property
    def resource_limits(self):
        return json.loads(self.service.limits) if self.service else {}


class OwlHosts(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(80), unique=True, nullable=False)
    name = db.Column(db.String(128), nullable=False)
    docker_endpoint = db.Column(db.String(512), nullable=False, unique=True)
    docker_tls_ca = db.Column(db.String(512), nullable=True)
    docker_tls_cert = db.Column(db.String(512), nullable=True)
    docker_tls_key = db.Column(db.String(512), nullable=True)
    frp_endpoint = db.Column(db.String(512), nullable=False, unique=True)
    frp_username = db.Column(db.String(128), nullable=False)
    frp_password_ref = db.Column(db.String(512), nullable=False)
    frp_config_ref = db.Column(db.String(512), nullable=False)
    frp_ca_file = db.Column(db.String(512), nullable=True)
    public_address = db.Column(db.String(255), nullable=False)
    proxy_network = db.Column(db.String(128), nullable=False, default="ctfd_frp_containers")
    port_min = db.Column(db.Integer, nullable=False, default=20000)
    port_max = db.Column(db.Integer, nullable=False, default=20099)
    max_containers = db.Column(db.Integer, nullable=True)
    status = db.Column(db.String(24), nullable=False, default="recovering")
    docker_status = db.Column(db.String(24), nullable=False, default="unknown")
    proxy_status = db.Column(db.String(24), nullable=False, default="unknown")
    generation = db.Column(db.Integer, nullable=False, default=0)
    checked_at = db.Column(db.DateTime, nullable=True)
    last_error = db.Column(db.String(255), nullable=True)
    lease_token = db.Column(db.String(32), nullable=True)
    lease_until = db.Column(db.DateTime, nullable=True)
    config_digest = db.Column(db.String(64), nullable=True)
    failures = db.Column(db.Integer, nullable=False, default=0)
    retry_at = db.Column(db.DateTime, nullable=True)


class OwlInstances(db.Model):
    id = db.Column(db.String(32), primary_key=True)
    host_id = db.Column(db.Integer, db.ForeignKey("owl_hosts.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, nullable=True, index=True)
    challenge_id = db.Column(db.Integer, nullable=False, index=True)
    instance_mode = db.Column(db.String(32), nullable=False)
    generation = db.Column(db.Integer, nullable=False)
    desired_state = db.Column(db.String(16), nullable=False, default="running")
    status = db.Column(db.String(24), nullable=False, default="pending")
    spec = db.Column(db.Text, nullable=False, default="{}")
    legacy_project = db.Column(db.String(128), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.datetime.utcnow)
    last_error = db.Column(db.String(255), nullable=True)
    host = db.relationship("OwlHosts", lazy="select")
    services = db.relationship("OwlServiceContainers", lazy="select")


class OwlServiceContainers(db.Model):
    __table_args__ = (
        db.UniqueConstraint("instance_id", "service_name"),
        db.UniqueConstraint("host_id", "port"),
    )
    id = db.Column(db.Integer, primary_key=True)
    instance_id = db.Column(db.String(32), db.ForeignKey("owl_instances.id"), nullable=False, index=True)
    host_id = db.Column(db.Integer, db.ForeignKey("owl_hosts.id"), nullable=False)
    service_name = db.Column(db.String(128), nullable=False)
    name = db.Column(db.String(255), nullable=False)
    docker_id = db.Column(db.String(64), nullable=True)
    image_id = db.Column(db.String(128), nullable=True)
    docker_status = db.Column(db.String(24), nullable=False, default="pending")
    health_status = db.Column(db.String(24), nullable=False, default="unknown")
    proxy_status = db.Column(db.String(24), nullable=False, default="disabled")
    port = db.Column(db.Integer, nullable=True)
    target_port = db.Column(db.Integer, nullable=True)
    limits = db.Column(db.Text, nullable=False, default="{}")
    removed = db.Column(db.Boolean, nullable=False, default=False)


class OwlRuntimeState(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    installation_id = db.Column(db.String(32), nullable=False)
    revision = db.Column(db.Integer, nullable=False, default=0)
    cursor = db.Column(db.Integer, nullable=False, default=0)
    schema_version = db.Column(db.Integer, nullable=False, default=0)


class OwlLaunchLocks(db.Model):
    """A short-lived lock to prevent concurrent instance launches per owner."""

    user_id = db.Column(db.Integer, primary_key=True)
    challenge_id = db.Column(db.Integer, nullable=True)
    start_time = db.Column(db.DateTime, nullable=False, default=datetime.datetime.now(datetime.timezone.utc))

    def __init__(self, *args, **kwargs):
        super(OwlLaunchLocks, self).__init__(**kwargs)


class OwlSharedSessions(db.Model):
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    challenge_id = db.Column(db.Integer, db.ForeignKey("challenges.id"), primary_key=True)
    last_seen = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.datetime.now(datetime.timezone.utc),
    )

    user = db.relationship("Users", foreign_keys="OwlSharedSessions.user_id", lazy="select")
    challenge = db.relationship(
        "Challenges", foreign_keys="OwlSharedSessions.challenge_id", lazy="select"
    )

    def __init__(self, *args, **kwargs):
        super(OwlSharedSessions, self).__init__(**kwargs)
