import datetime

import pytest
from flask import request
from CTFd.models import Solves, Teams, Users, db
from CTFd.utils import set_config
from CTFd.utils.security.auth import generate_user_token

from conftest import DBUtils, add_host, hosts, models, owl, runtime


CHALLENGE_TYPES = [
    owl.DynamicCheckValueChallenge,
    owl.SharedDynamicCheckValueChallenge,
    owl.MultiDynamicCheckValueChallenge,
]


@pytest.mark.parametrize("challenge_type", CHALLENGE_TYPES, ids=lambda item: item.id)
@pytest.mark.parametrize("decay", [0, 10])
def test_correct_dynamic_flag_is_persisted_through_attempt_api(app, entities, fake_runtime, challenge_type, decay):
    set_config("challenge_visibility", "private")
    host_id = add_host()
    challenge = challenge_type.challenge_model(
        name="Scoring regression", category="web", value=500, minimum=100, decay=decay,
        type=challenge_type.id, dirname="tasks/sanity-task", flag_type="dynamic", state="visible",
    )
    db.session.add(challenge)
    db.session.commit()
    user_id, challenge_id = entities.users[1], challenge.id
    shared = challenge_type.instance_mode == "shared"
    instance_id = runtime.create_instance(
        None if shared else user_id, challenge_id, challenge_type.instance_mode, [(challenge_id, 1)],
    )
    if shared:
        DBUtils.touch_shared_session(user_id, challenge_id)
    runtime.reconcile_host(host_id)
    flag = models.OwlContainers.query.filter_by(instance_id=instance_id).first().flag
    user = Users.query.get(user_id)
    token = generate_user_token(user, expiration=hosts.utcnow() + datetime.timedelta(days=1)).value
    client = app.test_client()
    headers = {"Authorization": f"Token {token}", "Content-Type": "application/json"}
    response = client.post(
        "/api/v1/challenges/attempt",
        json={"challenge_id": challenge_id, "submission": flag},
        headers=headers,
    )
    assert response.status_code == 200, response.json
    assert response.json and response.json.get("data"), response.get_data(as_text=True)
    assert response.json["data"]["status"] == "correct"
    solve = Solves.query.filter_by(user_id=user_id, challenge_id=challenge_id).one()
    assert solve.provided == flag
    challenge = challenge_type.challenge_model.query.get(challenge_id)
    assert challenge.value == 500
    assert challenge.decay == max(1, decay)


@pytest.mark.parametrize("challenge_type", CHALLENGE_TYPES, ids=lambda item: item.id)
@pytest.mark.parametrize("mode", ["users", "teams"])
def test_solve_and_update_share_curve_and_exclude_hidden_or_banned_accounts(app, challenge_type, mode):
    set_config("user_mode", mode)
    challenge = challenge_type.challenge_model(
        name="Dynamic scoring", category="web", value=500, minimum=100, decay=2, type=challenge_type.id,
    )
    db.session.add(challenge)
    db.session.commit()
    with app.test_request_context(json={"initial": 500, "decay": 2, "minimum": 100}):
        challenge_type.update(challenge, request)
    assert challenge.value == 500

    for index, (hidden, banned, expected) in enumerate([
        (True, False, 500), (False, True, 500),
        (False, False, 500), (False, False, 400),
        (False, False, 100), (False, False, 100),
    ]):
        user = Users(name=f"solver-{index}", email=f"solver-{index}@example.org", password="test")
        db.session.add(user)
        if mode == "teams":
            team = Teams(name=f"team-{index}", hidden=hidden, banned=banned)
            db.session.add(team)
            db.session.flush()
            user.team_id = team.id
        else:
            team = None
            user.hidden, user.banned = hidden, banned
        db.session.commit()
        with app.test_request_context(
            json={"submission": "correct-flag"}, environ_base={"REMOTE_ADDR": "127.0.0.1"},
        ):
            challenge_type.solve(user, team, challenge, request)
        assert challenge.value == expected
        with app.test_request_context(json={"description": "Updated description"}):
            challenge_type.update(challenge, request)
        assert challenge.value == expected


@pytest.mark.parametrize("challenge_type", CHALLENGE_TYPES, ids=lambda item: item.id)
def test_update_repairs_zero_decay(app, challenge_type):
    challenge = challenge_type.challenge_model(
        name="Legacy scoring", category="web", value=100, minimum=0, type=challenge_type.id,
    )
    db.session.add(challenge)
    db.session.commit()
    assert challenge.decay == 0
    with app.test_request_context(json={"description": "Editable without a division error"}):
        challenge_type.update(challenge, request)
    assert challenge.decay == 1
    assert challenge.value == 100
