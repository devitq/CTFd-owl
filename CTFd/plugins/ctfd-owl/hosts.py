import os
from pathlib import Path

import yaml
from flask import jsonify, render_template, request

from CTFd.utils.decorators import admins_only
from .models import OwlHosts
from .utils.host_utils import apply_hosts, delete_host, host_config, serialize_host, set_host_status
from .utils.runtime import reconcile_host


def register_host_routes(blueprint):
    @blueprint.route("/admin/hosts", methods=["GET", "POST"])
    @admins_only
    def hosts():
        if request.method == "POST":
            try:
                keys = apply_hosts({"version": 1, "hosts": [request.get_json()]})
                return jsonify(success=True, keys=keys), 201
            except (ValueError, yaml.YAMLError) as error:
                return jsonify(success=False, msg=str(error)), 400
        rows = OwlHosts.query.order_by(OwlHosts.id).all()
        if request.is_json or request.accept_mimetypes.best == "application/json":
            return jsonify(success=True, hosts=[serialize_host(host) for host in rows])
        document = yaml.safe_dump({"version": 1, "hosts": [host_config(host) for host in rows]}, sort_keys=False)
        return render_template("hosts.html", hosts=[serialize_host(host) for host in rows], host_yaml=document)

    @blueprint.route("/admin/hosts/apply", methods=["POST"])
    @admins_only
    def apply():
        try:
            document = request.get_json()
            if isinstance(document, dict) and set(document) == {"yaml"}:
                document = document["yaml"]
            result = apply_hosts(document, validate_only=request.args.get("validate") == "true")
            return jsonify(success=True, hosts=result)
        except (ValueError, yaml.YAMLError) as error:
            return jsonify(success=False, msg=str(error)), 400

    @blueprint.route("/admin/hosts/reload", methods=["POST"])
    @admins_only
    def reload_hosts():
        path = os.environ.get("OWL_HOSTS_FILE")
        if not path:
            return jsonify(success=False, msg="OWL_HOSTS_FILE is not configured"), 400
        try:
            keys = apply_hosts(Path(path).read_text())
            return jsonify(success=True, keys=keys)
        except OSError:
            return jsonify(success=False, msg="Unable to read OWL_HOSTS_FILE"), 400
        except (ValueError, yaml.YAMLError) as error:
            return jsonify(success=False, msg=str(error)), 400

    @blueprint.route("/admin/hosts/<key>", methods=["GET", "PATCH", "DELETE"])
    @admins_only
    def host_detail(key):
        host = OwlHosts.query.filter_by(key=key).first_or_404()
        try:
            if request.method == "PATCH":
                data = request.get_json()
                if not isinstance(data, dict):
                    raise ValueError("Host configuration must be an object")
                if "key" in data and data["key"] != key:
                    raise ValueError("Host keys cannot be changed")
                apply_hosts({"version": 1, "hosts": [dict(data, key=key)]})
            elif request.method == "DELETE":
                delete_host(key)
                return jsonify(success=True)
            return jsonify(success=True, host=serialize_host(host, include_containers=True))
        except ValueError as error:
            return jsonify(success=False, msg=str(error)), 400

    @blueprint.route("/admin/hosts/<key>/<action>", methods=["POST"])
    @admins_only
    def host_action(key, action):
        host = OwlHosts.query.filter_by(key=key).first_or_404()
        if action in ("online", "offline"):
            set_host_status(key, action)
        elif action == "reconcile":
            reconcile_host(host.id)
        else:
            return jsonify(success=False, msg="Unknown host action"), 404
        return jsonify(success=True, host=serialize_host(host))
