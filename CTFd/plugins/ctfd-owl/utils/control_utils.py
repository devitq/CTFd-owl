import time

from flask import session
from sqlalchemy.sql import and_

from CTFd.models import Challenges, Users
from .db_utils import DBUtils
from .runtime import create_instance, stop_instances
from ..models import DynamicCheckChallenge, MultiDynamicCheckChallenge


class ControlUtil:
    @staticmethod
    def is_multi(challenge) -> bool:
        return isinstance(challenge, MultiDynamicCheckChallenge) or (
            str(getattr(challenge, "type", "") or "") == "dynamic_check_docker_multi"
        )

    @staticmethod
    def multi_anchor_id(challenge) -> int:
        """Return the group anchor (parent) challenge id for a multitask challenge."""
        return int(getattr(challenge, "parent_id", None) or challenge.id)

    @staticmethod
    def get_multi_group_tasks(anchor_id):
        """Return all tasks (parent + children) of a multitask group, ordered by flag_index."""
        tasks = (
            MultiDynamicCheckChallenge.query.filter(
                (MultiDynamicCheckChallenge.id == anchor_id)
                | (MultiDynamicCheckChallenge.parent_id == anchor_id)
            ).all()
        )
        tasks.sort(key=lambda t: (int(t.flag_index or 1), int(t.id)))
        return tasks

    @staticmethod
    def new_container(user_id, challenge_id, prefix, instance_mode="personal"):
        challenge = DynamicCheckChallenge.query.filter_by(id=challenge_id).first()
        if ControlUtil.is_multi(challenge):
            return ControlUtil.new_multi_container(user_id, challenge, prefix, instance_mode)

        create_instance(user_id, challenge_id, instance_mode, [(challenge_id, 1)])
        return True

    @staticmethod
    def new_multi_container(user_id, challenge, prefix, instance_mode="personal"):
        anchor_id = ControlUtil.multi_anchor_id(challenge)
        task_specs = [(int(t.id), int(t.flag_index or 1)) for t in ControlUtil.get_multi_group_tasks(anchor_id)]
        if not task_specs:
            raise ValueError("Multitask group has no tasks")
        create_instance(user_id, anchor_id, instance_mode, task_specs)
        return True

    @staticmethod
    def destroy_container(user_id):
        stop_instances(user_id=user_id)
        return True

    @staticmethod
    def destroy_container_for_challenge(user_id, challenge_id):
        stop_instances(user_id=user_id, challenge_id=challenge_id)
        return True

    @staticmethod
    def destroy_multi_container(user_id, challenge):
        return ControlUtil.destroy_container_for_challenge(user_id, challenge.id)

    @staticmethod
    def expired_container(user_id):
        DBUtils.renew_current_container(user_id=user_id)

    @staticmethod
    def expired_container_for_challenge(user_id, challenge_id):
        challenge = DynamicCheckChallenge.query.filter_by(id=challenge_id).first()
        if ControlUtil.is_multi(challenge):
            anchor_id = ControlUtil.multi_anchor_id(challenge)
            task_ids = [t.id for t in ControlUtil.get_multi_group_tasks(anchor_id)]
            DBUtils.renew_current_container_for_challenges(user_id=user_id, challenge_ids=task_ids)
            return
        DBUtils.renew_current_container_for_challenge(user_id=user_id, challenge_id=challenge_id)

    @staticmethod
    def get_container(user_id):
        return DBUtils.get_current_containers(user_id=user_id)

    @staticmethod
    def get_container_for_challenge(user_id, challenge_id, include_stopping=False):
        return DBUtils.get_current_containers_for_challenge(
            user_id=user_id, challenge_id=challenge_id, include_stopping=include_stopping,
        )

    @staticmethod
    def check_challenge(challenge_id, user_id):
        user = Users.query.filter_by(id=user_id).first()

        if user.type == "admin":
            Challenges.query.filter(
                Challenges.id == challenge_id
            ).first_or_404()
        else:
            Challenges.query.filter(
                Challenges.id == challenge_id,
                and_(Challenges.state != "hidden", Challenges.state != "locked"),
            ).first_or_404()

    @staticmethod
    def frequency_limit():
        if "limit" not in session:
            session["limit"] = int(time.time())
            return False

        if int(time.time()) - session["limit"] < 1:
            return True

        session["limit"] = int(time.time())
        return False
