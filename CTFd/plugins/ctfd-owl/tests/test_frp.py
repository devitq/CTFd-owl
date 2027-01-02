import base64
import json
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from conftest import add_host, frp_utils, models, runtime


def test_frp_auth_reload_retry_and_drift_repair(app, monkeypatch):
    monkeypatch.setenv("TEST_FRP_PASSWORD", "configured-password")
    monkeypatch.setenv("TEST_FRP_CONFIG", 'serverAddr = "frps"\nserverPort = 7000\n')
    state = {"config": "", "active": {}, "reloads": 0, "fail_reload": True}
    expected_auth = "Basic " + base64.b64encode(b"owl:configured-password").decode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, status=200):
            self.send_response(status)
            self.end_headers()
            self.wfile.write(body.encode())

        def do_GET(self):
            if self.headers.get("Authorization") != expected_auth:
                return self.reply("", 401)
            if self.path == "/api/config":
                return self.reply(state["config"])
            if self.path == "/api/reload":
                state["reloads"] += 1
                if state["fail_reload"]:
                    state["fail_reload"] = False
                    return self.reply("", 500)
                state["active"] = tomllib.loads(state["config"])
                return self.reply("{}")
            return self.reply(json.dumps({
                protocol: [
                    {"name": proxy["name"], "status": "running"}
                    for proxy in state["active"].get("proxies", []) if proxy["type"] == protocol
                ]
                for protocol in ("tcp", "udp")
            }))

        def do_PUT(self):
            if self.headers.get("Authorization") != expected_auth:
                return self.reply("", 401)
            state["config"] = self.rfile.read(int(self.headers["Content-Length"])).decode()
            self.reply("{}")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host = models.OwlHosts.query.get(add_host())
    host.frp_endpoint = f"http://127.0.0.1:{server.server_port}"
    service = SimpleNamespace(id=1, instance_id="instance", name="backend", port=20000, target_port=8080, proxy_status="pending")
    client = frp_utils.FrpClient(host, "installation")
    try:
        with pytest.raises(RuntimeError, match="HTTP 500"):
            client.reconcile([service], lambda: None)
        assert host.config_digest is None
        client.reconcile([service], lambda: None)
        assert service.proxy_status == "ready"
        assert state["reloads"] == 2
        client.reconcile([service], lambda: None)
        assert state["reloads"] == 2
        state["config"] = 'serverAddr = "wrong"'
        client.reconcile([service], lambda: None)
        assert state["reloads"] == 3
        client.reconcile([], lambda: None)
        assert state["active"].get("proxies") == []
    finally:
        client.close()
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture
def settling_frp(app, monkeypatch):
    monkeypatch.setenv("TEST_FRP_PASSWORD", "configured-password")
    monkeypatch.setenv("TEST_FRP_CONFIG", 'serverAddr = "frps"\nserverPort = 7000\n')
    host = models.OwlHosts.query.get(add_host())
    service = SimpleNamespace(
        id=1, instance_id="instance", name="backend", port=20000, target_port=8080, proxy_status="pending",
    )
    client = frp_utils.FrpClient(host, "installation")
    ready = {
        protocol: [{"name": client.proxy_name(service, protocol), "status": "running"}]
        for protocol in ("tcp", "udp")
    }
    state = SimpleNamespace(config="", responses=[ready], requests=[], status_reads=0, now=0.0, sleeps=[])

    def request(method, path, **kwargs):
        state.requests.append((method, path))
        if path == "/api/config":
            if method == "PUT":
                state.config = kwargs["data"].decode()
            return SimpleNamespace(text=state.config)
        if path == "/api/status":
            state.status_reads += 1
            response = state.responses.pop(0) if len(state.responses) > 1 else state.responses[0]
            return SimpleNamespace(json=lambda: response)
        assert path == "/api/reload"

    def sleep(delay):
        state.sleeps.append(delay)
        state.now = round(state.now + delay, 10)

    monkeypatch.setattr(client, "request", request)
    monkeypatch.setattr(frp_utils, "time", SimpleNamespace(monotonic=lambda: state.now, sleep=sleep))
    yield SimpleNamespace(client=client, host=host, service=service, ready=ready, state=state)
    client.close()


def test_frp_waits_for_both_protocols_in_the_same_pass(settling_frp):
    case = settling_frp
    case.state.responses = [
        {"tcp": case.ready["tcp"], "udp": []},
        {"tcp": case.ready["tcp"], "udp": [{"name": case.ready["udp"][0]["name"], "status": "new"}]},
        case.ready,
    ]
    case.client.reconcile([case.service], lambda: None)
    assert case.service.proxy_status == "ready"
    assert case.state.status_reads == 3
    assert case.state.now == pytest.approx(0.1)
    assert case.state.requests.count(("PUT", "/api/config")) == 1
    assert case.state.requests.count(("GET", "/api/reload")) == 1


def test_frp_waits_for_transient_stale_proxy_removal(settling_frp):
    case = settling_frp
    case.state.responses = [
        {"tcp": [{"name": "retired-proxy", "status": "running"}]},
        {},
    ]
    case.client.reconcile([], lambda: None)
    assert case.state.status_reads == 2
    assert case.state.now == pytest.approx(0.05)
    assert case.host.config_digest is not None


def test_frp_pending_registration_has_a_bounded_wait(settling_frp):
    case = settling_frp
    case.state.responses = [{"tcp": case.ready["tcp"], "udp": []}]
    case.client.reconcile([case.service], lambda: None)
    assert case.service.proxy_status == "pending"
    assert case.state.now == pytest.approx(0.5)
    assert case.state.status_reads == 11
    assert case.state.requests.count(("GET", "/api/reload")) == 1


def test_frp_unconfirmed_removal_still_blocks_cleanup(settling_frp):
    case = settling_frp
    case.state.responses = [{"tcp": [{"name": "retired-proxy", "status": "running"}]}]
    with pytest.raises(RuntimeError, match="still removing stale proxies"):
        case.client.reconcile([], lambda: None)
    assert case.host.config_digest is None
    assert case.state.now == pytest.approx(0.5)


def test_frp_settle_wait_aborts_when_host_lease_is_lost(settling_frp):
    case = settling_frp
    case.state.responses = [{}]

    def guard():
        if case.state.now > 0:
            raise runtime.LeaseLost()

    with pytest.raises(runtime.LeaseLost):
        case.client.reconcile([case.service], guard)
    assert case.state.status_reads == 1
    assert case.service.proxy_status == "pending"


def test_frp_registration_error_is_reported_without_waiting(settling_frp):
    case = settling_frp
    case.state.responses = [{
        "tcp": case.ready["tcp"],
        "udp": [{"name": case.ready["udp"][0]["name"], "status": "start error"}],
    }]
    case.client.reconcile([case.service], lambda: None)
    assert case.service.proxy_status == "error"
    assert case.state.sleeps == []
