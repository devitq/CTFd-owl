import re
import secrets
from string import digits, ascii_lowercase

from CTFd.models import Flags
from .db_utils import DBUtils
from ..models import DynamicCheckChallenge, OwlContainers


class DockerUtils:
    GEN_PLACEHOLDER = re.compile(r"\$\[!gen(?::(\d+))?!\]")

    @staticmethod
    def gen_flag():
        configs = DBUtils.get_all_configs()
        prefix = (configs.get("docker_flag_prefix") or "").strip()
        try:
            length = int(configs.get("docker_dynamic_flag_length", "32") or 32)
        except (ValueError, TypeError):
            length = 32
        length = max(0, min(length, 4096))
        for _ in range(100):
            flag = prefix + "{" + "".join(secrets.choice(digits + ascii_lowercase) for _ in range(length)) + "}"
            if OwlContainers.query.filter_by(flag=flag).first() is None:
                return flag
        raise ValueError("Flag length is too small to generate a unique flag")

    @staticmethod
    def gen_flag_from_template(template):
        configs = DBUtils.get_all_configs()
        try:
            default_length = int(configs.get("docker_semi_dynamic_flag_length", "6") or 6)
        except (ValueError, TypeError):
            default_length = 6

        def replace(match):
            length = int(match.group(1)) if match.group(1) is not None else default_length
            return "".join(secrets.choice(digits + ascii_lowercase) for _ in range(max(0, min(length, 4096))))

        for _ in range(100):
            flag = DockerUtils.GEN_PLACEHOLDER.sub(replace, template)
            if OwlContainers.query.filter_by(flag=flag).first() is None:
                return flag
        raise ValueError("Flag template cannot produce a unique flag")

    @staticmethod
    def _is_shared_instance(challenge):
        instance_mode = str(getattr(challenge, "instance_mode", "") or "").strip().lower()
        if instance_mode:
            return instance_mode == "shared"
        return str(getattr(challenge, "type", "") or "").strip().lower() == "dynamic_check_docker_shared"

    @staticmethod
    def get_instance_basename(user_id, challenge_id, configs=None, challenge=None):
        cfg = configs or DBUtils.get_all_configs()
        chal = challenge or DynamicCheckChallenge.query.filter_by(id=challenge_id).first_or_404()
        dirname = chal.dirname.split("/")[-1]
        prefix = str(cfg.get("docker_flag_prefix") or "").strip()
        owner = "shared" if DockerUtils._is_shared_instance(chal) else f"u{user_id}"
        return f"{prefix}_{owner}_c{challenge_id}_{dirname}".lstrip("_").lower(), dirname

    @staticmethod
    def resolve_flag(challenge, challenge_id):
        if challenge.flag_type == "static":
            return Flags.query.filter_by(challenge_id=challenge_id).first_or_404().content
        flag_record = Flags.query.filter_by(challenge_id=challenge_id).first()
        template = flag_record.content if flag_record else ""
        if challenge.flag_type == "semi-dynamic":
            if not template or not DockerUtils.GEN_PLACEHOLDER.search(template):
                raise ValueError("Semi-dynamic flag template must contain $[!gen!] or $[!gen:N!] placeholder")
            return DockerUtils.gen_flag_from_template(template)
        if template and DockerUtils.GEN_PLACEHOLDER.search(template):
            return DockerUtils.gen_flag_from_template(template)
        return DockerUtils.gen_flag()
