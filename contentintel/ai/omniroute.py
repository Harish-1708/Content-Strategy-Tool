"""OmniRoute as the second gateway beside FreeLLMAPI.

OmniRoute (https://github.com/diegosouzapw/OmniRoute, MIT, installed from npm at a PINNED version) is run on localhost for the length of one job. This tool starts it, logs in with a password it makes up for
this run, creates one client key, and registers each enabled provider's key with it; the router then calls it like any OpenAI-style endpoint. The ORDER of providers, the failover between them and the
fallback to Claude are the tool's own ranked lanes (ai_lanes.yaml), never OmniRoute's: OmniRoute only holds the connections. It is never exposed beyond localhost, no key is written to a file in the
repository or printed, and its data folder is scratch space that is thrown away with the run.
"""
import json
import os
import re
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

from . import clients as cl

LOGIN_ATTEMPTS, LOGIN_WAIT = 4, 2                                                    # a refused login is asked again this many times, this many seconds apart
PINNED_VERSION = "3.8.53"                                                            # the version the live proof was made on (2026-11-17); the workflow installs exactly this one


class OmniRouteError(Exception):
    pass


def entry_point(omni_dir):
    """The launcher inside an `npm install omniroute` folder (or the package folder itself), or None."""
    for rel in ("node_modules/omniroute/bin/omniroute.mjs", "bin/omniroute.mjs"):
        if omni_dir and Path(omni_dir, rel).is_file():
            return Path(omni_dir, rel)
    return None


class OmniRouteSidecar:
    def __init__(self, omni_dir, *, popen=subprocess.Popen, clock=time.monotonic, sleep=time.sleep):
        self.dir, self.popen, self.clock, self.sleep = omni_dir, popen, clock, sleep
        self.proc, self.base_url, self.log_path = None, "", None
        self.starts_made = 0                                                            # F23 item 10: how many times this server has been started (1 = first, 2 = new password and folders, 3 = after the reset tool)
        try:
            self.proof_wrong_starts = max(0, min(2, int(os.environ.get("CONTENTINTEL_OMNIROUTE_PROOF_WRONG_STARTS") or 0)))
        except ValueError:
            self.proof_wrong_starts = 0                                                 # OFF unless the owner ticks the proof input of the AI gateway workflow: a deliberate wrong login on the first N starts, to watch the recovery on a real server
        self.password = secrets.token_urlsafe(24)                                       # made up for this run; never stored
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def start(self, port, data_dir, log_path):
        launcher = entry_point(self.dir)
        if launcher is None:
            raise OmniRouteError(f"OmniRoute is not installed at {self.dir} (the workflow runs `npm install omniroute@{PINNED_VERSION}` there)")
        data_dir = Path(data_dir).resolve()                                             # F25 item 2.1: an ABSOLUTE data folder. A relative one was read again from the server's own working folder by the reset tool, which looked for the database at <cwd>/<relative path> (a doubled path) and found nothing
        self.base_url, self.log_path = f"http://127.0.0.1:{port}", Path(log_path)
        self._launch = (port, data_dir, log_path)
        self.starts_made += 1
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        home, cwd = Path(data_dir).parent / (Path(data_dir).name + "-home"), Path(data_dir).parent / (Path(data_dir).name + "-cwd")
        home.mkdir(parents=True, exist_ok=True)
        cwd.mkdir(parents=True, exist_ok=True)                                         # its own home and working folder: nothing a cached install or an earlier run left behind can reach this start
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "TMPDIR", "LANG", "NODE_OPTIONS")}
        env.update({"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local" / "share"), "DATA_DIR": str(data_dir), "PORT": str(port), "INITIAL_PASSWORD": self.password, "JWT_SECRET": secrets.token_hex(24), "API_KEY_SECRET": secrets.token_hex(24),
                    "STORAGE_ENCRYPTION_KEY": secrets.token_hex(16), "OMNIROUTE_HEADLESS": "1", "NEXT_TELEMETRY_DISABLED": "1"})
        self.proc = self.popen(["node", str(launcher), "serve", "--no-open", "--headless"], env=env, cwd=str(cwd), stdout=open(self.log_path, "w"), stderr=subprocess.STDOUT)
        return self

    def log_tail(self, lines=12):
        """The last lines of OmniRoute's own log, with this run's password and any key-looking text removed: what a refused login needs to be diagnosed from the run's output alone."""
        try:
            text = Path(self.log_path).read_text(encoding="utf-8", errors="replace")
        except (OSError, TypeError):
            return ""
        text = text.replace(self.password, "[hidden]")
        text = re.sub(r"(?i)(password|secret|token|key)[=: ]+\S{4,}", r"\1=[hidden]", text)
        return " | ".join(ln.strip() for ln in text.strip().splitlines()[-lines:] if ln.strip())[:900]

    def restart_fresh(self):
        """Stop this OmniRoute and start it again with a NEW password and brand-new data, home and working folders (a refused login can be a start that found old state): returns self, ready."""
        port, data_dir, log_path = self._launch
        self.stop()
        self.password = secrets.token_urlsafe(24)
        self._attempt = getattr(self, "_attempt", 0) + 1
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        return self.start(port, Path(str(data_dir) + f"-retry{self._attempt}"), log_path).wait_ready()

    def reset_password_and_restart(self, runner=subprocess.run):
        """F17 item 10, third and last start: with the server stopped, set the management password straight in OmniRoute's own database with its shipped reset tool (`bin/reset-password.mjs --password-stdin`, the data folder it was started with), then start it again on that same folder. A stored password that is not the one the start was given (whatever put it there) can no longer lock the run out. Returns self, ready."""
        port, data_dir, log_path = self._launch
        data_dir = Path(data_dir).resolve()                                             # the same absolute folder the server was started on, whatever working folder the tool runs in
        self.stop()
        launcher = entry_point(self.dir)
        tool = Path(launcher).parent / "reset-password.mjs"
        if not tool.is_file():
            raise OmniRouteError("OmniRoute's reset-password tool is not in this install, so the password could not be set directly")
        self.password = secrets.token_urlsafe(24)
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "TMPDIR", "LANG", "NODE_OPTIONS")}
        home = Path(data_dir).parent / (Path(data_dir).name + "-home")
        env.update({"HOME": str(home), "DATA_DIR": str(data_dir)})
        done = runner(["node", str(tool), "--password-stdin"], input=self.password, env=env, cwd=str(Path(data_dir).parent / (Path(data_dir).name + "-cwd")), capture_output=True, text=True, timeout=60)
        if done.returncode != 0:
            said = ((done.stdout or "") + (done.stderr or "")).replace(self.password, "[hidden]").strip().replace("\n", " | ")[-300:]
            found = [str(p) for p in sorted(Path(data_dir).parent.rglob("storage.sqlite"))[:4]]
            raise OmniRouteError(f"OmniRoute's reset-password tool failed (exit {done.returncode}): {said}" + (f" [the tool was given the data folder {data_dir}; database file(s) found under its parent folder: {', '.join(found) or 'none'}]" if "not found" in said.lower() else ""))
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        return self.start(port, data_dir, log_path).wait_ready()

    def _request(self, method, path, body=None, headers=None, timeout=20):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(raw) if raw.strip().startswith(("{", "[")) else {"_text": raw[:300]})
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, {"_text": raw[:300]}

    def wait_ready(self, timeout=90):
        end = self.clock() + timeout
        while self.clock() < end:
            if self.proc is not None and self.proc.poll() is not None:
                raise OmniRouteError(f"OmniRoute stopped while starting (exit {self.proc.returncode}); see its log")
            try:
                if self._request("GET", "/api/health", timeout=3)[0] == 200:
                    return self
            except (urllib.error.URLError, OSError, ValueError):
                pass
            self.sleep(1)
        raise OmniRouteError(f"OmniRoute did not answer on {self.base_url} within {timeout} seconds")

    def bootstrap(self, key_name="contentintel"):
        """Log in with this run's password and create the one client key the tool uses. Returns the key."""
        status, body = 0, {}
        for attempt in range(1, LOGIN_ATTEMPTS + 1):                                 # the server may answer its health check a moment before its first password is stored: ask again
            sent = "deliberately-wrong-" + secrets.token_hex(8) if (self.proof_wrong_starts and self.starts_made <= self.proof_wrong_starts) else self.password       # the proof switch: the real server gets a password it was not started with
            status, body = self._request("POST", "/api/auth/login", {"password": sent})
            if status == 200 and body.get("success"):
                break
            if attempt < LOGIN_ATTEMPTS:
                self.sleep(LOGIN_WAIT)
        if status != 200 or not body.get("success"):
            said = str(body.get("error") or body.get("message") or body.get("_text") or "")[:160].replace(self.password, "[hidden]")
            if self.proof_wrong_starts and self.starts_made <= self.proof_wrong_starts:
                raise OmniRouteError(f"OmniRoute refused the login it was started with (HTTP {status}, {LOGIN_ATTEMPTS} attempts; PROOF RUN: start {self.starts_made} was sent a deliberately wrong password, so this refusal is expected" + (f"; it said: {said}" if said else "") + ")")
            raise OmniRouteError(f"OmniRoute refused the login it was started with (HTTP {status}, {LOGIN_ATTEMPTS} attempts" + (f"; it said: {said}" if said else "") + ")")
        status, body = self._request("POST", "/api/keys", {"name": key_name})
        if status not in (200, 201) or not body.get("key"):
            raise OmniRouteError(f"OmniRoute did not create a client key (HTTP {status})")
        return str(body["key"])

    def add_provider(self, provider_id, name, api_key):
        """Register one provider's key under OmniRoute's own provider id (or a custom node's id). Returns the connection id."""
        status, body = self._request("POST", "/api/providers", {"provider": provider_id, "name": name, "apiKey": api_key, "isActive": True})
        connection = body.get("connection") if isinstance(body, dict) else None
        if status not in (200, 201) or not connection:
            raise OmniRouteError(f"OmniRoute did not accept the {provider_id} connection (HTTP {status})")
        connection_id = str(connection.get("id", ""))
        if not connection.get("isActive"):                                                  # a new connection starts inactive ("No active credentials for provider"): it is switched on here
            status, body = self._request("PUT", f"/api/providers/{connection_id}", {"isActive": True})
            if status != 200:
                raise OmniRouteError(f"OmniRoute did not switch the {provider_id} connection on (HTTP {status})")
        return connection_id

    def add_custom_node(self, name, prefix, base_url):
        """An OpenAI-compatible endpoint of your own (used to prove the wiring against a local stand-in). Returns the node's provider id."""
        status, body = self._request("POST", "/api/provider-nodes", {"name": name, "prefix": prefix, "baseUrl": base_url, "type": "openai-compatible", "apiType": "chat"})
        node = body.get("node") if isinstance(body, dict) else None
        if status not in (200, 201) or not node:
            raise OmniRouteError(f"OmniRoute did not accept the custom node (HTTP {status})")
        return str(node["id"])

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except Exception:                                                              # noqa: BLE001
                self.proc.kill()


class OmniRouteClient(cl.GatewayClient):
    """Calls OmniRoute's OpenAI-style endpoint on localhost. The approved model id of an OmniRoute provider is the id OmniRoute routes by (`provider/model`), so the route's own model is what is sent."""

    def complete(self, route, system, prompt, max_tokens, timeout=90, expect_platform=None, lane=None):
        return super().complete({**route, "gateway_model": route["model"]}, system, prompt, max_tokens, timeout=timeout, lane=lane)


class Sidecars:
    """More than one local gateway in one run (FreeLLMAPI and OmniRoute): stop() stops them all, and anything else asked of it is the first one's."""

    def __init__(self, *sides):
        self.sides = [s for s in sides if s is not None]

    def stop(self):
        for side in self.sides:
            try:
                side.stop()
            except Exception:                                                              # noqa: BLE001 - one that will not stop must not keep the others running
                pass

    def __getattr__(self, name):
        return getattr(self.sides[0], name)
