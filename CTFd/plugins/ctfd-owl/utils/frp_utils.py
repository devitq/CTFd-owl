import os
import re
import time
import tomllib
from hashlib import sha256

import requests
import tomli_w

from .host_utils import resolve_secret


PROXY_SETTLE_TIMEOUT = 0.5
PROXY_STATUS_INTERVAL = 0.05


class FrpClient:
    def __init__(self, host, installation_id):
        self.host = host
        self.installation_id = installation_id
        self.session = requests.Session()
        self.session.auth = (host.frp_username, resolve_secret(host.frp_password_ref))
        self.session.verify = host.frp_ca_file or True

    def close(self):
        self.session.close()

    def request(self, method, path, **kwargs):
        response = self.session.request(
            method, self.host.frp_endpoint + path, timeout=(5, 15), allow_redirects=False, **kwargs,
        )
        if response.status_code != 200:
            raise RuntimeError(f"FRP API returned HTTP {response.status_code}")
        return response

    def proxy_name(self, service, protocol):
        return f"owl_{self.installation_id[:8]}_{service.instance_id}_{service.id}_{protocol}"

    def render(self, services):
        base = tomllib.loads(resolve_secret(self.host.frp_config_ref))

        def expand(value):
            if isinstance(value, dict):
                return {key: expand(item) for key, item in value.items()}
            if isinstance(value, list):
                return [expand(item) for item in value]
            if isinstance(value, str):
                def replace(match):
                    result = os.environ.get(match.group(1))
                    if not result:
                        raise ValueError("FRP configuration references an unavailable environment variable")
                    return result
                return re.sub(r"\{\{\s*\.Envs\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}", replace, value)
            return value

        base = expand(base)
        web = base.setdefault("webServer", {})
        web["user"], web["password"] = self.session.auth
        base["proxies"] = [
            {
                "name": self.proxy_name(service, protocol),
                "type": protocol,
                "localIP": service.name,
                "localPort": service.target_port,
                "remotePort": service.port,
            }
            for service in sorted(services, key=lambda row: row.id)
            for protocol in ("tcp", "udp")
        ]
        return tomli_w.dumps(base)

    def reconcile(self, services, guard):
        config = self.render(services)
        digest = sha256(config.encode()).hexdigest()
        current = self.request("GET", "/api/config").text
        if current != config:
            guard()
            self.request("PUT", "/api/config", data=config.encode(), headers={"Content-Type": "text/plain"})
        if current != config or self.host.config_digest != digest:
            guard()
            self.request("GET", "/api/reload")
            self.host.config_digest = digest
        expected = {self.proxy_name(service, protocol) for service in services for protocol in ("tcp", "udp")}
        deadline = time.monotonic() + PROXY_SETTLE_TIMEOUT
        while True:
            guard()
            response = self.request("GET", "/api/status").json()
            if not isinstance(response, dict):
                raise ValueError("Invalid FRP status response")
            statuses = {}
            for protocol in ("tcp", "udp"):
                for proxy in response.get(protocol) or []:
                    statuses[proxy["name"]] = proxy.get("status", "unknown")
            stale = any(name not in expected and status != "closed" for name, status in statuses.items())
            for service in services:
                observed = [statuses.get(self.proxy_name(service, protocol)) for protocol in ("tcp", "udp")]
                if all(status == "running" for status in observed):
                    service.proxy_status = "ready"
                elif any(status in ("start error", "error", "closed") for status in observed):
                    service.proxy_status = "error"
                else:
                    service.proxy_status = "pending"
            if not stale and all(service.proxy_status != "pending" for service in services):
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if stale:
                    self.host.config_digest = None
                    raise RuntimeError("FRP is still removing stale proxies")
                return
            time.sleep(min(PROXY_STATUS_INTERVAL, remaining))
