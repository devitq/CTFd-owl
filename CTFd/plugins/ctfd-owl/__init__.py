from __future__ import division  # Use floating point for math calculations

import datetime
import logging
import os
import sys

from flask import render_template, request, jsonify, Blueprint, url_for
from flask_apscheduler import APScheduler

from CTFd.utils import get_config
from CTFd.utils.user import get_current_user as ctfd_get_current_user
from CTFd.models import Users
from CTFd.plugins import (
    register_plugin_assets_directory, register_plugin_script, register_plugin_stylesheet,
    register_admin_plugin_script, register_admin_plugin_stylesheet,
)
from CTFd.plugins.challenges import CHALLENGE_CLASSES
from CTFd.utils.decorators import admins_only, authed_only
from .challenge_type import (
    DynamicCheckValueChallenge,
    SharedDynamicCheckValueChallenge,
    MultiDynamicCheckValueChallenge,
)
from .utils.control_utils import ControlUtil
from .utils.db_utils import DBUtils
from .extensions import get_mode
from .utils.host_utils import initialize_runtime
from .utils.runtime import reconcile_all, stop_instances
from .utils.task_spec import default_resource_limits
from .hosts import register_host_routes
from .utils.labels_utils import LabelsUtils
from .models import DynamicCheckChallenge, OwlContainers, OwlInstances


def _utcnow():
    return DBUtils.utcnow()


def _challenge_instance_mode(challenge) -> str:
    if str(getattr(challenge, "type", "") or "").strip().lower() == SharedDynamicCheckValueChallenge.id:
        return "shared"
    return "personal"


def _shared_owner_payload():
    """A synthetic, user-agnostic owner for shared instances.

    Shared instances are communal and not tied to whoever launched them, so we
    present them as owned by "Shared" instead of exposing a real user.
    """
    return {
        "id": 0,
        "name": "Shared",
        "url": None,
    }


def _normalize_admin_container_tab(raw_tab):
    tab = str(raw_tab or "").strip().lower()
    if tab == "shared":
        return "shared"
    return "personal"


def _serialize_container_rows(rows, configs):
    data = []
    stopping_instances = set()
    for container in rows:
        if container.status == "stopping":
            instance = container.instance
            if instance.id in stopping_instances:
                continue
            stopping_instances.add(instance.id)
            data.append({
                "remaining_time": 0,
                "status": "stopping",
                "cleanup_delayed": bool(instance.last_error or instance.host.last_error),
            })
            continue
        labels_obj = LabelsUtils.loads_labels(getattr(container, "labels", "{}") or "{}")
        data.append({
            "port": container.port,
            "remaining_time": DBUtils.get_container_remaining_time(container, configs),
            "labels": labels_obj,
            "address": container.public_address,
            "status": container.status,
            "docker_status": container.docker_status,
            "health_status": container.health_status,
            "proxy_status": container.proxy_status,
        })
    return data


def load(app):
    plugin_name = __name__.split('.')[-1]
    app.db.create_all()

    DBUtils.ensure_schema()
    initialize_runtime()
    
    register_plugin_assets_directory(
        app, base_path=f"/plugins/{plugin_name}/assets",
        endpoint=f'plugins.{plugin_name}.assets'
    )

    status_script = f"/plugins/{plugin_name}/assets/js/service_status.js"
    status_style = f"/plugins/{plugin_name}/assets/css/service_status.css"
    register_plugin_script(status_script)
    register_plugin_stylesheet(status_style)
    register_admin_plugin_script(status_script)
    register_admin_plugin_stylesheet(status_style)

    # Load instances UI globally via Plugins.scripts (do not hardcode into themes).
    if register_plugin_script:
        script_path = f"/plugins/{plugin_name}/assets/js/instances.js"
        try:
            register_plugin_script(script_path)
        except TypeError:
            # Some versions include `app` as the first arg.
            register_plugin_script(app, script_path)

    DynamicCheckValueChallenge.templates = {
        "create": f"/plugins/{plugin_name}/assets/html/personal/create.html",
        "update": f"/plugins/{plugin_name}/assets/html/personal/update.html",
        "view": f"/plugins/{plugin_name}/assets/html/personal/view.html",
    }
    DynamicCheckValueChallenge.scripts = {
        "create": f"/plugins/{plugin_name}/assets/js/create.js",
        "update": f"/plugins/{plugin_name}/assets/js/update.js",
        "view": f"/plugins/{plugin_name}/assets/js/view.js",
    }
    CHALLENGE_CLASSES["dynamic_check_docker"] = DynamicCheckValueChallenge
    SharedDynamicCheckValueChallenge.templates = {
        "create": f"/plugins/{plugin_name}/assets/html/shared/create.html",
        "update": f"/plugins/{plugin_name}/assets/html/shared/update.html",
        "view": f"/plugins/{plugin_name}/assets/html/shared/view.html",
    }
    SharedDynamicCheckValueChallenge.scripts = {
        "create": f"/plugins/{plugin_name}/assets/js/create.js",
        "update": f"/plugins/{plugin_name}/assets/js/update.js",
        "view": f"/plugins/{plugin_name}/assets/js/view.js",
    }
    CHALLENGE_CLASSES[SharedDynamicCheckValueChallenge.id] = SharedDynamicCheckValueChallenge
    MultiDynamicCheckValueChallenge.templates = {
        "create": f"/plugins/{plugin_name}/assets/html/multi/create.html",
        "update": f"/plugins/{plugin_name}/assets/html/multi/update.html",
        "view": f"/plugins/{plugin_name}/assets/html/personal/view.html",
    }
    MultiDynamicCheckValueChallenge.scripts = {
        "create": f"/plugins/{plugin_name}/assets/js/create.js",
        "update": f"/plugins/{plugin_name}/assets/js/update.js",
        "view": f"/plugins/{plugin_name}/assets/js/view.js",
    }
    CHALLENGE_CLASSES[MultiDynamicCheckValueChallenge.id] = MultiDynamicCheckValueChallenge

    owl_blueprint = Blueprint(
        "ctfd-owl",
        __name__,
        template_folder="templates",
        static_folder="assets",
        url_prefix="/plugins/ctfd-owl"
    )
    register_host_routes(owl_blueprint)

    log_dir = app.config["LOG_FOLDER"]
    logger_owl = logging.getLogger("owl")
    logger_owl.setLevel(logging.INFO)
    logs = {
        "owl": os.path.join(log_dir, "owl.log"),
    }
    try:
        for log in logs.values():
            if not os.path.exists(log):
                open(log, "a").close()
        container_log = logging.handlers.RotatingFileHandler(
            logs["owl"], maxBytes=10000
        )
        logger_owl.addHandler(container_log)
    except IOError:
        pass

    stdout = logging.StreamHandler(stream=sys.stdout)
    logger_owl.addHandler(stdout)
    logger_owl.propagate = 0

    @owl_blueprint.route('/admin/settings', methods=['GET'])
    @admins_only
    def admin_list_configs():
        configs = DBUtils.get_all_configs()
        ctfd_user_mode = get_config("user_mode")
        return render_template('configs.html', configs=configs, ctfd_user_mode=ctfd_user_mode)

    @owl_blueprint.route('/admin/settings', methods=['PATCH'])
    @admins_only
    def admin_save_configs():
        req = request.get_json()
        if not isinstance(req, dict):
            return jsonify(success=False, msg="Settings must be a JSON object"), 400
        try:
            default_resource_limits(req)
        except ValueError as error:
            return jsonify(success=False, msg=str(error)), 400
        for key in ("docker_default_cpus", "docker_default_memory"):
            if key in req:
                req[key] = "" if req[key] is None else str(req[key]).strip()
        DBUtils.save_all_configs(req.items())
        return jsonify({'success': True})

    @owl_blueprint.route('/notifications/settings', methods=['GET'])
    def notifications_settings():
        configs = DBUtils.get_all_configs()
        notifications_mode = configs.get('owl_notifications_mode', 'toast')
        toast_strategy = configs.get('owl_toast_strategy', 'auto')
        return jsonify({
            'notifications_mode': notifications_mode,
            'toast_strategy': toast_strategy,
        })

    @owl_blueprint.route('/ui/settings', methods=['GET'])
    def ui_settings():
        configs = DBUtils.get_all_configs()
        raw = configs.get('instances_menu_enabled', 'true')
        if isinstance(raw, bool):
            enabled = raw
        else:
            s = str(raw).strip().lower()
            if s in ('1', 'true', 'yes', 'on'):
                enabled = True
            elif s in ('0', 'false', 'no', 'off', ''):
                enabled = False
            else:
                # Backward/edge compatibility: handle serialized arrays like "['false', 'true']".
                enabled = 'true' in s and 'false' not in s
                if 'true' in s and 'false' in s:
                    enabled = True
        return jsonify({'instances_menu_enabled': enabled})

    @owl_blueprint.route('/admin/containers/count', methods=['GET'])
    @admins_only
    def admin_list_containers_json():
        alive_count = DBUtils.get_all_alive_container_count()
        count = DBUtils.get_all_container_count()
        return {"alive_count": alive_count, "count": count}

    @owl_blueprint.route("/admin/containers", methods=['GET'])
    @admins_only
    # list alive containers
    def admin_list_containers():
        mode = get_mode()
        configs = DBUtils.get_all_configs()
        active_tab = _normalize_admin_container_tab(request.args.get("tab", "personal"))
        page = abs(request.args.get("page", 1, type=int))
        results_per_page = 50
        page_start = results_per_page * (page - 1)
        page_end = results_per_page * (page - 1) + results_per_page

        count = DBUtils.get_all_alive_container_count_for_mode(instance_mode=active_tab)
        containers = DBUtils.get_all_alive_container_page_for_mode(page_start, page_end, instance_mode=active_tab)
        personal_count = DBUtils.get_all_alive_container_count_for_mode(instance_mode="personal")
        shared_count = DBUtils.get_all_alive_container_count_for_mode(instance_mode="shared")

        pages = int(count / results_per_page) + (count % results_per_page > 0)
        return render_template("containers.html", containers=containers, pages=pages, curr_page=page,
                               curr_page_start=page_start, configs=configs, mode=mode,
                               active_tab=active_tab, personal_count=personal_count, shared_count=shared_count)

    @owl_blueprint.route("/admin/containers", methods=['PATCH'])
    @admins_only
    def admin_expired_container():
        container_id = request.args.get('container_id', type=int)
        user_id = request.args.get('user_id', type=int)
        if container_id:
            c = OwlContainers.query.filter_by(id=container_id).first()
            if not c:
                return jsonify({'success': False, 'msg': 'Container not found'})
            if not c.instance or c.instance.desired_state != "running" or c.status != "running":
                return jsonify({'success': False, 'msg': 'Only running instances can be renewed'}), 409
            if str(getattr(c, "instance_mode", "personal") or "personal").lower() == "shared":
                DBUtils.touch_shared_container(challenge_id=c.challenge_id, increment_renew=True)
            else:
                ControlUtil.expired_container_for_challenge(user_id=c.user_id, challenge_id=c.challenge_id)
        elif user_id:
            ControlUtil.expired_container(user_id=user_id)
        else:
            return jsonify({'success': False, 'msg': 'Missing user_id or container_id'})
        return jsonify({'success': True})

    @owl_blueprint.route("/admin/containers", methods=['DELETE'])
    @admins_only
    def admin_delete_container():
        container_id = request.args.get('container_id', type=int)
        user_id = request.args.get('user_id', type=int)
        if container_id:
            c = OwlContainers.query.filter_by(id=container_id).first()
            if not c:
                return jsonify({'success': False, 'msg': 'Container not found'})
            stop_instances(instance_ids=[c.instance_id])
        elif user_id:
            ControlUtil.destroy_container(user_id)
        else:
            return jsonify({'success': False, 'msg': 'Missing user_id or container_id'})
        return jsonify({'success': True})

    @owl_blueprint.route('/container', methods=['GET'])
    @authed_only
    def list_container():
        try:
            viewer = ctfd_get_current_user()
            viewer_id = int(viewer.id)
            viewer_team_id = getattr(viewer, 'team_id', None)
            challenge_id = request.args.get('challenge_id', type=int)
            ControlUtil.check_challenge(challenge_id, viewer_id)
            configs = DBUtils.get_all_configs()
            ctfd_user_mode = get_config('user_mode')
            effective_mode = get_mode()
            challenge = DynamicCheckChallenge.query.filter(DynamicCheckChallenge.id == challenge_id).first_or_404()

            if _challenge_instance_mode(challenge) == "shared":
                shared_rows = DBUtils.get_shared_container_rows(challenge_id=challenge_id, include_stopping=True)
                if shared_rows and shared_rows[0].status == "stopping":
                    return jsonify({
                        'success': True, 'instance_mode': 'shared',
                        'containers_data': _serialize_container_rows(shared_rows, configs),
                        'manage_owner_user_id': None,
                    })
                if shared_rows and not DBUtils.is_container_alive(shared_rows[0], configs):
                    shared_rows = None

                has_access = DBUtils.has_active_shared_session(
                    user_id=viewer_id,
                    challenge_id=challenge_id,
                    configs=configs,
                )
                active_users = DBUtils.get_active_shared_session_count(challenge_id=challenge_id, configs=configs)

                if shared_rows and has_access:
                    owner_obj = _shared_owner_payload()

                    return jsonify({
                        'success': True,
                        'ip': shared_rows[0].public_address,
                        'containers_data': _serialize_container_rows(shared_rows, configs),
                        'manage_owner_user_id': None,
                        'owners': [owner_obj],
                        'owner': owner_obj,
                        'effective_mode': effective_mode,
                        'instance_mode': 'shared',
                        'shared_active_users': active_users,
                    })

                warm_remaining = 0
                if shared_rows:
                    if active_users > 0:
                        warm_remaining = DBUtils.get_container_remaining_time(shared_rows[0], configs)
                    else:
                        warm_remaining = DBUtils.get_shared_idle_remaining(shared_rows[0], configs)

                return jsonify({
                    'success': True,
                    'instance_mode': 'shared',
                    'warm_available': bool(shared_rows),
                    'warm_remaining_time': warm_remaining,
                    'shared_active_users': active_users,
                    'orphaned': OwlContainers.query.filter_by(challenge_id=challenge_id, instance_mode="shared").filter(
                        OwlContainers.instance.has(status="orphaned"),
                    ).first() is not None,
                })

            # Visibility semantics:
            # - users: only show current user's instance
            # - teams: allow access to any teammate instance (still owned per-user)
            requested_owner_user_id = request.args.get('owner_user_id', type=int)

            manage_owner_user_id = viewer_id
            data: list[OwlContainers] = ControlUtil.get_container_for_challenge(
                user_id=viewer_id, challenge_id=challenge_id, include_stopping=True,
            )

            if effective_mode == 'teams' and ctfd_user_mode == 'teams' and viewer_team_id:
                # Optional explicit selection.
                if requested_owner_user_id and int(requested_owner_user_id) != int(viewer_id):
                    target = Users.query.filter_by(id=requested_owner_user_id).first()
                    if target and target.team_id == viewer_team_id:
                        cand = ControlUtil.get_container_for_challenge(
                            user_id=int(requested_owner_user_id), challenge_id=challenge_id, include_stopping=True,
                        )
                        if cand:
                            manage_owner_user_id = int(requested_owner_user_id)
                            data = cand

                # If user has no own instance, fall back to the newest teammate instance for display.
                if not data:
                    timeout = int(configs.get("docker_timeout", "3600"))
                    threshold = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(seconds=timeout)
                    member_ids = [m.id for m in Users.query.filter_by(team_id=viewer_team_id).all()]
                    if member_ids:
                        candidate = DBUtils.display_container_query().filter(
                            OwlContainers.challenge_id == challenge_id,
                            OwlContainers.user_id.in_(member_ids),
                            (OwlContainers.start_time >= threshold) | OwlContainers.instance.has(status="stopping"),
                        ).order_by(OwlContainers.start_time.desc()).first()
                        if candidate:
                            manage_owner_user_id = int(candidate.user_id)
                            data = ControlUtil.get_container_for_challenge(
                                user_id=manage_owner_user_id, challenge_id=challenge_id, include_stopping=True,
                            )

            containers_data = []
            if data is not None:
                owners_map = {}
                for container in data:
                    if manage_owner_user_id is not None and int(container.user_id) != int(manage_owner_user_id):
                        continue
                    labels_obj = LabelsUtils.loads_labels(getattr(container, "labels", "{}") or "{}")
                    if container.user_id not in owners_map:
                        owners_map[int(container.user_id)] = {
                            'id': int(container.user_id),
                            'name': container.user.name if getattr(container, 'user', None) else str(container.user_id),
                            'url': url_for('users.public', user_id=container.user_id),
                        }
                containers_data = _serialize_container_rows(
                    [container for container in data if container.user_id == manage_owner_user_id], configs,
                )

                owner_obj = owners_map.get(int(manage_owner_user_id)) if manage_owner_user_id is not None else None
                return jsonify({'success': True, 'ip': data[0].public_address,
                                'containers_data': containers_data,
                                'manage_owner_user_id': manage_owner_user_id,
                                'owners': list(owners_map.values()),
                                'owner': owner_obj,
                                'effective_mode': effective_mode,
                                'instance_mode': 'personal'})
            else:
                orphan = OwlContainers.query.filter_by(user_id=viewer_id, challenge_id=challenge_id).filter(
                    OwlContainers.instance.has(status="orphaned"),
                ).first()
                return jsonify({'success': True, 'instance_mode': 'personal', 'orphaned': orphan is not None})
        except Exception as e:
            import traceback
            return jsonify({'success': False, 'msg': str(e) + traceback.format_exc()})

    @owl_blueprint.route('/container', methods=['POST'])
    @authed_only
    def new_container():
        try:
            viewer = ctfd_get_current_user()
            viewer_id = int(viewer.id)
            viewer_team_id = getattr(viewer, 'team_id', None)
            effective_mode = get_mode()
            owner_user_id = viewer_id

            if ControlUtil.frequency_limit():
                return jsonify({'success': False, 'msg': 'Frequency limit, wait at least 1 second'})

            challenge_id = request.args.get('challenge_id', type=int)
            ControlUtil.check_challenge(challenge_id, viewer_id)

            configs = DBUtils.get_all_configs()
            dynamic_docker_challenge = DynamicCheckChallenge.query \
                .filter(DynamicCheckChallenge.id == challenge_id) \
                .first_or_404()
            instance_mode = _challenge_instance_mode(dynamic_docker_challenge)

            if instance_mode == "shared":
                lock_user_id = -int(challenge_id)
                if not DBUtils.acquire_launch_lock(user_id=lock_user_id, challenge_id=challenge_id, ttl_seconds=120):
                    return jsonify({'success': False, 'msg': 'Shared instance launch already in progress, please wait'})

                try:
                    shared_rows = DBUtils.get_shared_container_rows(challenge_id=challenge_id, include_stopping=True)
                    if shared_rows and shared_rows[0].status == "stopping":
                        return jsonify({'success': False, 'msg': 'Shared instance cleanup is still in progress'}), 409
                    if shared_rows and not DBUtils.is_container_alive(shared_rows[0], configs):
                        ControlUtil.destroy_container_for_challenge(
                            user_id=shared_rows[0].user_id,
                            challenge_id=challenge_id,
                        )
                        shared_rows = None

                    if shared_rows:
                        DBUtils.touch_shared_session(user_id=viewer_id, challenge_id=challenge_id)
                        DBUtils.touch_shared_container(challenge_id=challenge_id, increment_renew=False)
                        return jsonify({'success': True, 'msg': 'Connected to the shared instance'})

                    current_count = DBUtils.get_all_alive_container_count()
                    if configs.get("docker_max_container_count") not in (None, "", "None"):
                        if int(configs.get("docker_max_container_count")) <= int(current_count):
                            return jsonify({'success': False, 'msg': 'Maximum container count exceeded'})

                    try:
                        result = ControlUtil.new_container(
                            user_id=None,
                            challenge_id=challenge_id,
                            prefix=configs.get("docker_flag_prefix"),
                            instance_mode="shared",
                        )
                        if isinstance(result, bool):
                            DBUtils.touch_shared_session(user_id=viewer_id, challenge_id=challenge_id)
                            return jsonify({'success': True, 'status': 'pending', 'msg': 'Shared instance deployment queued'}), 202
                        else:
                            return jsonify({'success': False, 'msg': str(result)})
                    except Exception as e:
                        return jsonify({
                            'success': False,
                            'msg': 'Failed to launch shared instance, please contact the admin (Error type: {} Error message: {})'.format(
                                e.__class__.__name__, e
                            )
                        })
                finally:
                    DBUtils.release_launch_lock(user_id=lock_user_id)

            # Prevent concurrent launches per owner.
            if not DBUtils.acquire_launch_lock(user_id=owner_user_id, challenge_id=challenge_id, ttl_seconds=120):
                return jsonify({'success': False, 'msg': 'Instance launch already in progress, please wait'})

            try:
                # Disallow duplicate instance for the same challenge.
                exist_for_chal = ControlUtil.get_container_for_challenge(
                    user_id=owner_user_id, challenge_id=challenge_id, include_stopping=True,
                )
                if exist_for_chal:
                    if exist_for_chal[0].status == "stopping":
                        return jsonify({'success': False, 'msg': 'Instance cleanup is still in progress'}), 409
                    return jsonify({'success': False, 'msg': 'You already have an instance for this challenge'})

                ctfd_user_mode = get_config('user_mode')

                # Enforce per-user max instances (alive), counted by distinct challenge_id.
                # Applies per actual user, even when visibility is team.
                max_per_user = int(configs.get('instances_max_per_user', '1') or '1')
                if max_per_user > 0:
                    alive_for_user = DBUtils.get_alive_instance_count_for_user(user_id=owner_user_id)
                    if alive_for_user >= max_per_user:
                        return jsonify({'success': False, 'msg': f'Maximum instances per user exceeded ({max_per_user})'})

                # Enforce per-team max instances (alive) when user is in a team.
                # Default is "auto" = team size.
                if ctfd_user_mode == 'teams':
                    if viewer_team_id:
                        members = Users.query.filter_by(team_id=viewer_team_id).all()
                        member_ids = [m.id for m in members]
                        team_size = len(member_ids)
                        raw_team_max = (configs.get('instances_max_per_team', 'auto') or 'auto')
                        if str(raw_team_max).lower() == 'auto':
                            max_per_team = team_size
                        else:
                            max_per_team = int(raw_team_max)
                        if max_per_team > 0:
                            alive_for_team = DBUtils.get_alive_instance_count_for_team(member_ids)
                            if alive_for_team >= max_per_team:
                                return jsonify({'success': False, 'msg': f'Maximum instances per team exceeded ({max_per_team})'})

                current_count = DBUtils.get_all_alive_container_count()
                # print(configs.get("docker_max_container_count"))
                if configs.get("docker_max_container_count") not in (None, "", "None"):
                    if int(configs.get("docker_max_container_count")) <= int(current_count):
                        return jsonify({'success': False, 'msg': 'Maximum container count exceeded'})

                try:
                    result = ControlUtil.new_container(user_id=owner_user_id, challenge_id=challenge_id,
                                                       prefix=configs.get("docker_flag_prefix"))
                    if isinstance(result, bool):
                        return jsonify({'success': True, 'status': 'pending', 'msg': 'Your instance deployment is queued'}), 202
                    else:
                        return jsonify({'success': False, 'msg': str(result)})
                except Exception as e:
                    return jsonify({'success': False,
                                    'msg': 'Failed to launch instance, please contact the admin (Error type: {} Error message: {})'.format(
                                        e.__class__.__name__, e)})
            finally:
                DBUtils.release_launch_lock(user_id=owner_user_id)
        except Exception as e:
            return jsonify({'success': False, 'msg': str(e)})

    @owl_blueprint.route('/container', methods=['DELETE'])
    @authed_only
    def destroy_container():
        viewer = ctfd_get_current_user()
        viewer_id = int(viewer.id)
        viewer_team_id = getattr(viewer, 'team_id', None)
        effective_mode = get_mode()
        base_owner_user_id = viewer_id
        challenge_id = request.args.get('challenge_id', type=int)

        if ControlUtil.frequency_limit():
            return jsonify({'success': False, 'msg': 'Frequency limit, wait at least 1 second'})

        configs = DBUtils.get_all_configs()
        ctfd_user_mode = get_config('user_mode')
        challenge = DynamicCheckChallenge.query.filter(DynamicCheckChallenge.id == challenge_id).first_or_404()

        if _challenge_instance_mode(challenge) == "shared":
            shared_rows = DBUtils.get_shared_container_rows(challenge_id=challenge_id)
            if not shared_rows:
                return jsonify({'success': False, 'msg': 'Shared instance not found'})

            DBUtils.remove_shared_session(user_id=viewer_id, challenge_id=challenge_id)
            active_users = DBUtils.get_active_shared_session_count(challenge_id=challenge_id, configs=configs)
            if active_users > 0:
                return jsonify({
                    'success': True,
                    'msg': 'Disconnected from the shared instance; other players are still using it',
                })

            DBUtils.mark_shared_container_idle(challenge_id=challenge_id)
            warm_remaining = DBUtils.get_shared_idle_timeout(configs)
            return jsonify({
                'success': True,
                'msg': f'Disconnected from the shared instance; it will remain available for about {warm_remaining}s',
            })

        owner_user_id = request.args.get('owner_user_id', type=int) or base_owner_user_id
        if effective_mode == 'teams' and ctfd_user_mode == 'teams' and viewer_team_id and int(owner_user_id) != int(viewer_id):
            target = Users.query.filter_by(id=owner_user_id).first()
            if not target or target.team_id != viewer_team_id:
                return jsonify({'success': False, 'msg': 'Invalid instance owner'})
        else:
            owner_user_id = base_owner_user_id

        if ControlUtil.destroy_container_for_challenge(user_id=owner_user_id, challenge_id=challenge_id):
            return jsonify({'success': True, 'status': 'stopping', 'msg': 'Shutdown in progress'}), 202
        return jsonify({'success': False, 'msg': 'Failed when destroy instance, please contact with the admin!'})

    @owl_blueprint.route('/container', methods=['PATCH'])
    @authed_only
    def renew_container():
        viewer = ctfd_get_current_user()
        viewer_id = int(viewer.id)
        viewer_team_id = getattr(viewer, 'team_id', None)
        effective_mode = get_mode()
        base_owner_user_id = viewer_id
        if ControlUtil.frequency_limit():
            return jsonify({'success': False, 'msg': 'Frequency limit, wait at least 1 second'})

        configs = DBUtils.get_all_configs()
        challenge_id = request.args.get('challenge_id', type=int)
        ControlUtil.check_challenge(challenge_id, viewer_id)
        docker_max_renew_count = int(configs.get("docker_max_renew_count") or 5)
        ctfd_user_mode = get_config('user_mode')
        challenge = DynamicCheckChallenge.query.filter(DynamicCheckChallenge.id == challenge_id).first_or_404()

        if _challenge_instance_mode(challenge) == "shared":
            shared_rows = DBUtils.get_shared_container_rows(challenge_id=challenge_id)
            if shared_rows is None or not DBUtils.is_container_alive(shared_rows[0], configs):
                return jsonify({'success': False, 'msg': 'Shared instance not found'})
            if shared_rows[0].status != "running":
                return jsonify({'success': False, 'msg': 'Shared instance is not running'}), 409
            if not DBUtils.has_active_shared_session(user_id=viewer_id, challenge_id=challenge_id, configs=configs):
                return jsonify({'success': False, 'msg': 'Join the shared instance before renewing it'})
            if shared_rows[0].renew_count >= docker_max_renew_count:
                return jsonify({'success': False, 'msg': 'Maximum renewals exceeded'})

            DBUtils.touch_shared_session(user_id=viewer_id, challenge_id=challenge_id)
            DBUtils.touch_shared_container(challenge_id=challenge_id, increment_renew=True)
            return jsonify({'success': True, 'msg': 'Shared instance has been renewed'})

        owner_user_id = request.args.get('owner_user_id', type=int) or base_owner_user_id
        if effective_mode == 'teams' and ctfd_user_mode == 'teams' and viewer_team_id and int(owner_user_id) != int(viewer_id):
            target = Users.query.filter_by(id=owner_user_id).first()
            if not target or target.team_id != viewer_team_id:
                return jsonify({'success': False, 'msg': 'Invalid instance owner'})
        else:
            owner_user_id = base_owner_user_id

        containers: list[OwlContainers] = DBUtils.get_current_containers_for_challenge(user_id=owner_user_id, challenge_id=challenge_id)
        if containers is None:
            return jsonify({'success': False, 'msg': 'Instance not found'})
        if containers[0].status != "running":
            return jsonify({'success': False, 'msg': 'Instance is not running'}), 409
        if containers[0].renew_count >= docker_max_renew_count:
            return jsonify({'success': False, 'msg': 'Maximum renewals exceeded'})

        ControlUtil.expired_container_for_challenge(user_id=owner_user_id, challenge_id=challenge_id)

        return jsonify({'success': True, 'msg': 'Your instance has been renewed'})

    @owl_blueprint.route('/instances', methods=['GET'])
    @authed_only
    def list_instances():
        """List all alive instances for the current user or their team."""
        viewer = ctfd_get_current_user()
        viewer_id = int(viewer.id)
        viewer_team_id = getattr(viewer, 'team_id', None)
        configs = DBUtils.get_all_configs()
        timeout = DBUtils.get_docker_timeout(configs)
        threshold = _utcnow() - datetime.timedelta(seconds=timeout)

        ctfd_user_mode = get_config('user_mode')
        effective_mode = get_mode()

        user_ids = [viewer_id]
        if ctfd_user_mode == 'teams' and viewer_team_id and effective_mode == 'teams':
            members = Users.query.filter_by(team_id=viewer_team_id).all()
            user_ids = [m.id for m in members]

        # Order by challenge_id so the group anchor (lowest id, created first) names the card.
        rows: list[OwlContainers] = DBUtils.display_container_query().filter(
            OwlContainers.user_id.in_(user_ids),
            OwlContainers.instance_mode != "shared",
            (OwlContainers.start_time >= threshold) | OwlContainers.instance.has(status="stopping"),
        ).order_by(OwlContainers.challenge_id.asc()).all()

        instances = {}
        seen_ports = {}
        for r in rows:
            # Group by docker_id so a multitask group's per-task rows collapse to one card.
            key = (int(r.user_id), str(r.docker_id))
            if key not in instances:
                remaining = timeout - (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - r.start_time).seconds
                instances[key] = {
                    'challenge_id': int(r.challenge_id),
                    'challenge_name': r.challenge.name if getattr(r, 'challenge', None) else str(r.challenge_id),
                    'owner_user_id': int(r.user_id),
                    'owner_name': r.user.name if getattr(r, 'user', None) else str(r.user_id),
                    'owner_url': url_for('users.public', user_id=r.user_id),
                    'remaining_time': max(0, remaining),
                    'instance_mode': 'personal',
                    'services': [],
                    'address': r.public_address,
                    'status': r.status,
                }
                seen_ports[key] = set()

            if r.status == "stopping":
                instances[key]['remaining_time'] = 0
                instances[key]['services'] = _serialize_container_rows([r], configs)
                continue
            if int(r.port) in seen_ports[key]:
                continue
            seen_ports[key].add(int(r.port))

            labels_obj = LabelsUtils.loads_labels(getattr(r, 'labels', '{}') or '{}')
            instances[key]['services'].append({
                'port': int(r.port),
                'labels': labels_obj,
                'address': r.public_address,
                'status': r.status,
                'docker_status': r.docker_status,
                'health_status': r.health_status,
                'proxy_status': r.proxy_status,
            })

        for challenge_id in DBUtils.get_active_shared_session_challenge_ids(user_id=viewer_id, configs=configs):
            shared_rows = DBUtils.get_shared_container_rows(challenge_id=challenge_id, include_stopping=True)
            if not shared_rows or (shared_rows[0].status != "stopping" and not DBUtils.is_container_alive(shared_rows[0], configs)):
                continue

            owner = _shared_owner_payload()
            key = ("shared", int(challenge_id), str(shared_rows[0].docker_id))
            if key not in instances:
                instances[key] = {
                    'challenge_id': int(challenge_id),
                    'challenge_name': shared_rows[0].challenge.name if getattr(shared_rows[0], 'challenge', None) else str(challenge_id),
                    'owner_user_id': owner['id'],
                    'owner_name': owner['name'],
                    'owner_url': owner['url'],
                    'remaining_time': DBUtils.get_container_remaining_time(shared_rows[0], configs),
                    'instance_mode': 'shared',
                    'services': [],
                    'address': shared_rows[0].public_address,
                    'status': shared_rows[0].status,
                }

            if shared_rows[0].status == "stopping":
                instances[key]['remaining_time'] = 0
                instances[key]['services'] = _serialize_container_rows(shared_rows, configs)
                continue
            for row in shared_rows:
                labels_obj = LabelsUtils.loads_labels(getattr(row, 'labels', '{}') or '{}')
                instances[key]['services'].append({
                    'port': int(row.port),
                    'labels': labels_obj,
                    'address': row.public_address,
                    'status': row.status,
                    'docker_status': row.docker_status,
                    'health_status': row.health_status,
                    'proxy_status': row.proxy_status,
                })

        result = list(instances.values())

        # Sort: own first, then by challenge name.
        result.sort(key=lambda x: (0 if int(x['owner_user_id']) == int(viewer.id) else 1, x.get('challenge_name', '')))
        return jsonify({'success': True, 'instances': result})

    def auto_clean_container():
        with app.app_context():
            DBUtils.cleanup_expired_shared_sessions()
            results = DBUtils.get_all_expired_container()
            expired = {row.instance_id for row in results}
            overdue = OwlInstances.query.filter(
                OwlInstances.desired_state == "running",
                OwlInstances.status.in_(("pending", "starting")),
                OwlInstances.created_at < _utcnow() - datetime.timedelta(minutes=10),
            ).all()
            expired.update(instance.id for instance in overdue)
            if expired:
                stop_instances(instance_ids=expired)
        reconcile_all(app)

    app.register_blueprint(owl_blueprint)

    if not app.config.get("TESTING"):
        scheduler = APScheduler()
        scheduler.init_app(app)
        scheduler.start()
        scheduler.add_job(
            id='owl-auto-clean', func=auto_clean_container, trigger="interval",
            seconds=10, max_instances=1, coalesce=True,
        )
        scheduler.add_job(
            id='owl-provision', func=reconcile_all, args=[app, True], trigger="interval",
            seconds=1, max_instances=1, coalesce=True,
        )
        print("[CTFd Owl] Started successfully")
