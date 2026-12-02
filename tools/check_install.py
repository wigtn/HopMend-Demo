"""Install the finished HopMend package in a clean virtual environment from its own files and check what it does (spec A10). $0.

    python3 tools/check_install.py --archive <hopmend-package.tar.gz> [--python python3.12] [--private-strings <file outside the repository>]

Steps: the archive must pass `tools/check_package.py`; it is unpacked into a fresh folder under /tmp; a new virtual environment installs
`edgeprobation[demo]` from the packaged wheels only (`pip --no-index --find-links`, no config file, no proxy, empty HOME); `hopmend --synthetic` is
started on a free local port; `GET /api/hopmend/state` must answer 200 with the synthetic marker and `GET /hopmend` must answer 200; a request that
carries a probe string must leave no trace in the server log; then the install log and the server log get the same string checks as the package
(home and build paths, secret shapes, the private-string list).

Network isolation. On macOS the install and the server run inside a sandbox profile that refuses every connection except the loopback interface,
and a control experiment first shows that the sandbox is what refuses an outside connection (the same probe, with the same environment, is not refused without the sandbox and is refused with it). Only then is the result `PASS` (exit code 0): the install and the start
were checked with outside access closed, which is what the word "offline" may be used for. Where the isolation is not applied or not shown to work
(Linux, `--no-sandbox`, no `sandbox-exec`, a sandbox that does not refuse) the result is `PASS-INSTALL-ONLY` (exit code 3): the package installed from
its own files and the server started, but nothing stopped an outside call, so it is not an A10 pass and "offline" may not be claimed.
Prints `PASS`, `PASS-INSTALL-ONLY`, or `FAIL <CODE>` (the package check's codes, INSTALL, STRING; exit code 1). It never prints a log line, a path or
an exception text. A result holds for this machine, this Python and this platform's wheels; it is not a security audit of the dependencies.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_package as K  # noqa: E402

PROBE = "probe-question-4f9c1e"
SANDBOX = "(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip \"localhost:*\"))"
START_TIMEOUT = 40
INSTALL_TIMEOUT = 600


class Fail(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _env(home: Path) -> dict:
    return {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(home), "PIP_CONFIG_FILE": os.devnull, "PIP_NO_INDEX": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"}


PROBE_TARGET = ("203.0.113.1", 9)       # a documentation address (RFC 5737): nothing answers there, and the probe never sends a packet


def _probe_code(host: str, port: int) -> str:
    # a UDP connect() only selects the route; it sends nothing. A sandbox that refuses outside connections raises PermissionError there.
    return (f"import socket,sys\ns=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)\ntry:\n    s.connect(({host!r},{port}))\nexcept PermissionError:\n    sys.exit(7)\n"
            "except OSError:\n    sys.exit(8)\nsys.exit(0)")


def _run_probe(py: str, env: dict, host: str, port: int, sandboxed: bool):
    try:
        return subprocess.run(_wrap([py, "-c", _probe_code(host, port)], sandboxed), env=env, capture_output=True, timeout=30).returncode
    except (OSError, subprocess.SubprocessError):
        return None


def _isolation_effective(py: str, env: dict) -> bool:
    """True only when the sandbox is shown to be what refuses the outside connection. The same probe runs twice with the same environment:
    without the sandbox it must NOT fail with a permission error (the machine itself lets the connection be made), with the sandbox it must, and
    a connection to the loopback interface must still be allowed under it (the server needs it). If both runs raise a permission error, something
    other than the sandbox is the cause and the isolation is not shown. No packet leaves the machine: the probe is a UDP connect(), which sends nothing.
    (A listener on this machine's own non-loopback address cannot be used instead: sandbox-exec treats the machine's own addresses as local and lets
    that connection through, measured on macOS.)"""
    host, port = PROBE_TARGET
    plain = _run_probe(py, env, host, port, False)
    wrapped = _run_probe(py, env, host, port, True)
    loop = _run_probe(py, env, "127.0.0.1", port, True)
    return plain in (0, 8) and wrapped == 7 and loop == 0


def _wrap(cmd: list[str], sandboxed: bool) -> list[str]:
    return ["sandbox-exec", "-p", SANDBOX] + cmd if sandboxed else cmd


def _unpack(archive: Path, dest: Path) -> None:
    dest = dest.resolve()
    with tarfile.open(archive, "r:gz") as t:
        for m in t.getmembers():
            target = dest / m.name
            if not m.isfile() or dest not in target.resolve().parents:
                raise Fail("INSTALL")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(t.extractfile(m).read())


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url: str, timeout=5):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(url, timeout=timeout)


def _scan_log(path: Path, private: list[str]) -> None:
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    try:
        K._scan_strings(text, private, emails=False)
    except K.Fail:
        raise Fail("STRING")


def run(archive, python=None, sandbox=None, private_strings=None, keep=None, ui_dist=None) -> str:
    """Return "PASS" (isolation applied and shown), "PASS-INSTALL-ONLY" (installed and started without isolation) or "FAIL <CODE>"."""
    private = []
    if private_strings:
        private = [l.strip().casefold() for l in Path(private_strings).read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    verdict = K.check(archive, private_strings=private_strings, ui_dist=ui_dist)       # the package check needs the UI build it is vouched by (see check_package.py)
    if verdict != "PASS":
        return verdict
    if sandbox is None:
        sandbox = sys.platform == "darwin" and shutil.which("sandbox-exec") is not None
    work = Path(tempfile.mkdtemp(prefix="hopmend-a10-", dir="/tmp"))
    server = None
    try:
        pkg, logs, home, cwd = work / "pkg", work / "logs", work / "home", work / "cwd"
        for d in (pkg, logs, home, cwd):
            d.mkdir()
        _unpack(Path(archive), pkg)
        pkg = pkg / K.ROOT
        py = python or sys.executable
        env = _env(home)
        if sandbox and not _isolation_effective(py, env):
            sandbox = False
        if not sandbox:
            print("note: network isolation is not applied or not shown to work here; a pass is PASS-INSTALL-ONLY, not an A10 pass", file=sys.stderr)
        if subprocess.run([py, "-m", "venv", str(work / "venv")], env=env, cwd=cwd, capture_output=True, timeout=300).returncode != 0:
            raise Fail("INSTALL")
        wheel = next(pkg.glob("edgeprobation-*.whl"))
        with open(logs / "install.log", "w") as lf:
            r = subprocess.run(_wrap([str(work / "venv/bin/pip"), "install", "--no-index", "--find-links", str(pkg), "--find-links", str(pkg / "wheelhouse"),
                                      f"edgeprobation[demo] @ {wheel.as_uri()}"], sandbox), env=env, cwd=cwd, stdout=lf, stderr=subprocess.STDOUT, timeout=INSTALL_TIMEOUT)
        if r.returncode != 0:
            raise Fail("INSTALL")
        port = _free_port()
        with open(logs / "server.log", "w") as sf:
            server = subprocess.Popen(_wrap([str(work / "venv/bin/hopmend"), "--synthetic", "--port", str(port)], sandbox), env=env, cwd=cwd, stdout=sf, stderr=subprocess.STDOUT)
            base = f"http://127.0.0.1:{port}"
            state = None
            deadline = time.time() + START_TIMEOUT
            while time.time() < deadline and state is None:
                if server.poll() is not None:
                    raise Fail("INSTALL")
                try:
                    with _get(base + "/api/hopmend/state") as resp:
                        if resp.status == 200:
                            state = json.loads(resp.read().decode("utf-8"))
                except (urllib.error.URLError, OSError, ValueError):
                    time.sleep(0.5)
            if not isinstance(state, dict) or state.get("synthetic") is not True:
                raise Fail("INSTALL")
            with _get(base + "/hopmend") as resp:
                if resp.status != 200:
                    raise Fail("INSTALL")
            try:
                _get(base + f"/api/hopmend/state?q={PROBE}").read()
            except urllib.error.HTTPError:
                pass
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()
        log = (logs / "server.log").read_text(encoding="utf-8", errors="replace")
        if PROBE in log or "/api/hopmend" in log:
            raise Fail("STRING")                          # a request URL reached the log
        for name in ("install.log", "server.log"):
            _scan_log(logs / name, private)
        return "PASS" if sandbox else "PASS-INSTALL-ONLY"
    except Fail as e:
        return f"FAIL {e.code}"
    except Exception:                                    # nothing about the failure is printed
        if os.environ.get("HOPMEND_A10_TRACE") == "1":      # for the person debugging this tool only; off by default
            import traceback; traceback.print_exc()
        return "FAIL INSTALL"
    finally:
        if server is not None and server.poll() is None:
            server.kill()
        if keep:
            shutil.copytree(work / "logs", keep, dirs_exist_ok=True) if (work / "logs").exists() else None
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archive", required=True)
    ap.add_argument("--python", help="interpreter for the virtual environment (default: this one)")
    ap.add_argument("--private-strings")
    ap.add_argument("--ui-dist", help="the UI build (demo/dist) the screens in the archive must equal byte for byte; passed on to the package check, which fails FIELD without it")
    ap.add_argument("--no-sandbox", action="store_true", help="do not apply the macOS no-network sandbox (the result can then be at most PASS-INSTALL-ONLY)")
    ap.add_argument("--keep-logs", help="copy the install and server logs here for a person to read (they are not printed)")
    a = ap.parse_args(argv)
    v = run(a.archive, a.python, False if a.no_sandbox else None, a.private_strings, a.keep_logs, a.ui_dist)
    print(v)
    if v == "FAIL FIELD" and not a.ui_dist:
        print(K.NO_UI_DIST_NOTE, file=sys.stderr)
    return {"PASS": 0, "PASS-INSTALL-ONLY": 3}.get(v, 1)


if __name__ == "__main__":
    sys.exit(main())
