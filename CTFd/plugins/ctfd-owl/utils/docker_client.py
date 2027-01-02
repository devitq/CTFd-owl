import docker
from docker.errors import ImageNotFound, NotFound
from docker.types import Mount

from CTFd.models import db
from ..models import OwlServiceContainers


class DockerRuntime:
    def __init__(self, host, installation_id, guard):
        tls = None
        if host.docker_tls_ca or host.docker_tls_cert:
            tls = docker.tls.TLSConfig(
                ca_cert=host.docker_tls_ca,
                client_cert=(host.docker_tls_cert, host.docker_tls_key) if host.docker_tls_cert else None,
                verify=True,
            )
        self.client = docker.DockerClient(base_url=host.docker_endpoint, tls=tls, timeout=30)
        self.host = host
        self.installation_id = installation_id
        self.guard = guard

    def close(self):
        self.client.close()

    def check_connection(self):
        self.client.ping()
        self.client.networks.get(self.host.proxy_network)

    def labels(self, instance=None, service=None):
        labels = {"owl.runtime.installation": self.installation_id}
        if instance:
            labels.update({
                "owl.runtime.instance": instance.id,
                "owl.runtime.generation": str(instance.generation),
            })
        if service:
            labels["owl.runtime.service"] = service.service_name
        return labels

    def filters(self, instance=None):
        if instance and instance.legacy_project:
            return {"label": f"com.docker.compose.project={instance.legacy_project}"}
        return {"label": [f"{key}={value}" for key, value in self.labels(instance).items()]}

    def resource_name(self, instance, name):
        return f"owl-{self.installation_id[:8]}-{instance.id}-{name}"

    def network_name(self, instance, name, spec):
        if name == "net":
            return self.host.proxy_network
        options = spec["networks"][name]
        if options.get("external"):
            return options.get("name", name)
        return self.resource_name(instance, name)

    def ensure_resources(self, instance, spec):
        for name, options in spec["networks"].items():
            self.guard(instance)
            resolved = self.network_name(instance, name, spec)
            try:
                network = self.client.networks.get(resolved)
                if not options.get("external") and network.attrs.get("Labels", {}).get("owl.runtime.instance") != instance.id:
                    raise ValueError("An instance network name is already in use")
            except NotFound:
                if options.get("external"):
                    raise ValueError(f"Required external network {resolved} does not exist")
                self.client.networks.create(
                    resolved, driver="bridge", internal=bool(options.get("internal")),
                    labels=self.labels(instance),
                )
        for name, options in spec["volumes"].items():
            self.guard(instance)
            resolved = options.get("name", name) if options.get("external") else self.resource_name(instance, name)
            try:
                volume = self.client.volumes.get(resolved)
                if not options.get("external") and (volume.attrs.get("Labels") or {}).get("owl.runtime.instance") != instance.id:
                    raise ValueError("An instance volume name is already in use")
            except NotFound:
                if options.get("external"):
                    raise ValueError(f"Required external volume {resolved} does not exist")
                self.client.volumes.create(name=resolved, labels=self.labels(instance))

    def get_container(self, instance, service):
        self.guard(instance)
        container = None
        for identity in dict.fromkeys((service.docker_id, service.name)):
            if identity is None:
                continue
            try:
                container = self.client.containers.get(identity)
                break
            except NotFound:
                continue
        if container is None:
            return None
        labels = container.labels
        if instance.legacy_project:
            owned = labels.get("com.docker.compose.project") == instance.legacy_project
        else:
            owned = all(labels.get(key) == value for key, value in self.labels(instance, service).items())
        if not owned:
            raise ValueError("Container identity does not match the deployment")
        return container

    def ensure_image(self, instance, service, spec):
        self.guard(instance)
        if service.image_id:
            try:
                return self.client.images.get(service.image_id).id
            except ImageNotFound:
                pass
        if "build" in spec:
            build = spec["build"]
            tag = self.resource_name(instance, service.service_name).lower()
            stream = self.client.api.build(
                path=build["context"], dockerfile=build["dockerfile"],
                buildargs=build["args"], target=build.get("target"), tag=tag, rm=True, decode=True,
            )
            for event in stream:
                self.guard(instance)
                if event.get("error"):
                    raise RuntimeError(f"Image build failed for {service.service_name}")
            image = self.client.images.get(tag)
        else:
            try:
                image = self.client.images.get(spec["image"])
            except ImageNotFound:
                for event in self.client.api.pull(spec["image"], stream=True, decode=True):
                    self.guard(instance)
                    if event.get("error"):
                        raise RuntimeError(f"Image pull failed for {service.service_name}")
                image = self.client.images.get(spec["image"])
        self.guard(instance)
        service.image_id = image.id
        db.session.commit()
        return image.id

    def ensure_container(self, instance, service, spec, task):
        container = self.get_container(instance, service)
        if container is None:
            image = self.ensure_image(instance, service, spec)
            networks = list(spec["networks"])
            primary = self.network_name(instance, networks[0], task)
            aliases = self.network_aliases(service, networks[0], spec)
            mounts = []
            tmpfs = dict(spec.get("container_options", {}).get("tmpfs", {}))
            for mount in spec["volumes"]:
                if mount["type"] == "tmpfs" and mount.get("tmpfs_mode") == 0:
                    flags = ["mode=0000"]
                    if "tmpfs_size" in mount:
                        flags.append(f"size={mount['tmpfs_size']}")
                    if mount.get("read_only"):
                        flags.append("ro")
                    tmpfs[mount["target"]] = ",".join(flags)
                    continue
                source = mount["source"]
                if mount["type"] == "volume" and source is not None:
                    options = task["volumes"][source]
                    source = options.get("name", source) if options.get("external") else self.resource_name(instance, source)
                docker_mount = Mount(
                    target=mount["target"], source=source, type=mount["type"],
                    read_only=mount.get("read_only", False),
                    labels=self.labels(instance, service) if mount["type"] == "volume" and source is None else None,
                    **{key: mount[key] for key in ("consistency", "propagation", "no_copy", "tmpfs_size", "tmpfs_mode") if key in mount},
                )
                mounts.append(docker_mount)
            options = {key: spec[key] for key in (
                "command", "entrypoint", "working_dir", "user", "environment",
                "restart_policy", "healthcheck", "ports",
            ) if key in spec}
            options.update(spec.get("container_options", {}))
            if tmpfs:
                options["tmpfs"] = tmpfs
            self.guard(instance)
            container = self.client.containers.create(
                image, name=service.name,
                labels=dict(spec["labels"], **self.labels(instance, service)),
                network=primary, networking_config={
                    primary: self.client.api.create_endpoint_config(aliases=aliases),
                },
                mounts=mounts, **spec["limits"], **options,
            )
            self.guard(instance)
            service.docker_id = container.id
            db.session.commit()
        container.reload()
        for name in spec["networks"]:
            resolved = self.network_name(instance, name, task)
            if resolved not in container.attrs.get("NetworkSettings", {}).get("Networks", {}):
                self.guard(instance)
                self.client.networks.get(resolved).connect(container, aliases=self.network_aliases(service, name, spec))
        state = container.attrs["State"]
        completed = any(
            dependency.get(service.service_name) == "service_completed_successfully"
            for dependency in (item["depends_on"] for item in task["services"].values())
        )
        if state["Status"] in ("created", "exited") and not (completed and state["Status"] == "exited" and state.get("ExitCode") == 0):
            self.guard(instance)
            container.start()
            container.reload()
        self.observe(service, container, completed)
        return container

    def network_aliases(self, service, name, spec):
        aliases = [service.name]
        if name != "net":
            aliases.append(service.service_name)
            aliases.extend(spec["networks"][name]["aliases"])
        return aliases

    def observe(self, service, container, completed=False):
        state = container.attrs["State"]
        service.docker_id = container.id
        service.docker_status = state["Status"]
        service.health_status = state.get("Health", {}).get("Status", "none")
        if completed and state["Status"] == "exited" and state.get("ExitCode") == 0:
            service.health_status = "completed"

    def discover_legacy(self, instance):
        self.guard(instance, removing=instance.desired_state == "absent")
        containers = self.client.containers.list(all=True, filters=self.filters(instance))
        services = {row.name: row for row in instance.services}
        for container in containers:
            service = services.get(container.name)
            if service is None:
                service = OwlServiceContainers(
                    instance_id=instance.id, host_id=instance.host_id,
                    service_name=container.name, name=container.name,
                )
                db.session.add(service)
            self.observe(service, container)
        names = {container.name for container in containers}
        for service in services.values():
            if service.name not in names:
                service.docker_status = "missing"
        db.session.commit()
        db.session.expire(instance, ["services"])

    def remove_instance(self, instance):
        self.guard(instance, removing=True)
        containers = self.client.containers.list(all=True, filters=self.filters(instance))
        services = {service.name: service for service in instance.services}
        for container in containers:
            self.guard(instance, removing=True)
            try:
                container.remove(force=True, v=True)
            except NotFound:
                pass
            service = services.get(container.name)
            if service:
                service.docker_status = "missing"
                service.health_status = "unknown"
                self.guard(instance, removing=True)
        for collection in (self.client.networks, self.client.volumes):
            for resource in collection.list(filters=self.filters(instance)):
                self.guard(instance, removing=True)
                try:
                    resource.remove()
                except NotFound:
                    pass
        self.guard(instance, removing=True)
        for service in instance.services:
            service.docker_status = "missing"
            service.health_status = "unknown"

    def remove_untracked(self, instances):
        generations = {instance.id: str(instance.generation) for instance in instances}
        services = {instance.id: {service.service_name for service in instance.services} for instance in instances}
        for collection, is_container in (
            (self.client.containers, True), (self.client.networks, False), (self.client.volumes, False),
        ):
            kwargs = {"all": True} if is_container else {}
            for resource in collection.list(filters=self.filters(), **kwargs):
                labels = resource.labels if is_container else (resource.attrs.get("Labels") or {})
                instance_id = labels.get("owl.runtime.instance")
                if (
                    instance_id not in generations
                    or labels.get("owl.runtime.generation") != generations.get(instance_id)
                    or (is_container and labels.get("owl.runtime.service") not in services.get(instance_id, set()))
                ):
                    self.guard()
                    try:
                        resource.remove(force=True, v=True) if is_container else resource.remove()
                    except NotFound:
                        pass
