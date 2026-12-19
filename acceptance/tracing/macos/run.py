"""Private, single-use macOS RabbitMQ broker and Pika probe. Use --check to preflight only."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

sys.dont_write_bytecode = True
# Archives and expanded binaries must stay out of the checkout.
ROOT = Path(os.environ["ARC_BROKER_HOME"]).resolve()
OTP = ROOT / "otp"
RABBIT = ROOT / "rabbitmq_server-4.4.2"
ARCHIVES = {
    "rabbitmq-server-generic-unix-4.4.2.tar.xz": "0760d7f6e6701efce0cd2dd54a74eb17676b82934247b46cf674137c98d99280",
    "otp-aarch64-apple-darwin.tar.gz": "f9fce77979a54aac1e0a8a7b95c1fa4c2d2e54b4151901dec811b5998384efbb",
}
LOCAL = "127.0.0.1"
EPMD, AMQP, DISTRIBUTION = 24779, 24782, 24783
ACL = r"^guitar\.(events|orders|inventory|fulfillment|payments|delivery)$"


def preflight():
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        raise RuntimeError("This focused test requires macOS on Apple Silicon")
    if ROOT.is_relative_to(Path(__file__).resolve().parents[3]):
        raise RuntimeError("Use a separate temporary directory for the broker")
    if os.geteuid() == 0 or os.stat(ROOT).st_mode & 0o077 or os.stat(ROOT).st_uid != os.getuid():
        raise RuntimeError("Expected a private non-root test directory")
    for archive, expected in ARCHIVES.items():
        with (ROOT / archive).open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                raise RuntimeError("Upstream archive digest mismatch")
    for binary in (OTP / "bin/erl", OTP / "bin/epmd", RABBIT / "sbin/rabbitmq-server"):
        if not os.access(binary, os.X_OK):
            raise RuntimeError("Missing private executable")
    for port in (EPMD, AMQP, DISTRIBUTION):
        with socket.socket() as test:
            test.bind((LOCAL, port))


def settings(work, secret):
    # Only the salted hash goes into the one-use definitions. No built-in guest
    # user is seeded on a blank broker importing definitions at boot.
    salt = secrets.token_bytes(4)
    digest = base64.b64encode(salt + hashlib.sha256(salt + secret.encode()).digest()).decode()
    definitions = {
        "users": [{"name": "guitar", "tags": [], "password_hash": digest,
                   "hashing_algorithm": "rabbit_password_hashing_sha256"}],
        "vhosts": [{"name": "guitar"}],
        "permissions": [{"user": "guitar", "vhost": "guitar", "configure": ACL,
                         "write": ACL, "read": ACL}],
    }
    (work / "definitions.json").write_text(json.dumps(definitions))
    (work / "enabled_plugins").write_text("[].\n")
    (work / ".erlang.cookie").write_text(secrets.token_hex(24))
    (work / ".erlang.cookie").chmod(0o400)
    (work / "rabbitmq.conf").write_text(f"""listeners.tcp.1 = {LOCAL}:{AMQP}
distribution.listener.interface = {LOCAL}
distribution.listener.port_range.min = {DISTRIBUTION}
distribution.listener.port_range.max = {DISTRIBUTION}
definitions.import_backend = local_filesystem
definitions.local.path = {work}/definitions.json
loopback_users.guest = true
vm_memory_high_watermark.absolute = 180MiB
disk_free_limit.absolute = 128MB
log.console.level = warning
""")
    return {
        "HOME": str(work), "TMPDIR": str(work), "LANG": "en_US.UTF-8",
        "PATH": f"{OTP}/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "ERL_ROOTDIR": str(OTP), "ERL_EPMD_ADDRESS": LOCAL, "ERL_EPMD_PORT": str(EPMD),
        "ERL_CRASH_DUMP": "/dev/null", "ERL_FLAGS": "+S 1:1 +A 4 +SDcpu 1 +SDio 1",
        "RABBITMQ_NODENAME": "tracefixture@localhost",
        "RABBITMQ_CONFIG_FILE": str(work / "rabbitmq.conf"),
        "RABBITMQ_ENABLED_PLUGINS_FILE": str(work / "enabled_plugins"),
        "RABBITMQ_MNESIA_BASE": str(work / "db"),
        "RABBITMQ_LOG_BASE": str(work / "log"),
        "RABBITMQ_PID_FILE": str(work / "broker.pid"),
        "RABBITMQ_PLUGINS_EXPAND_DIR": str(work / "plugins"),
        "RABBITMQ_NODE_IP_ADDRESS": LOCAL, "RABBITMQ_NODE_PORT": str(AMQP),
        "RABBITMQ_DIST_PORT": str(DISTRIBUTION),
        "RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS":
            "-start_epmd false -kernel inet_dist_use_interface {127,0,0,1} +sbwt none +sbwtdcpu none +sbwtdio none",
        # Select the foreground exec path of the official launcher. No service manager.
        "RUNNING_UNDER_SYSTEMD": "true",
    }


def listeners(pid):
    result = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-iTCP",
                             "-sTCP:LISTEN", "-Fn"], capture_output=True, text=True, timeout=3)
    if result.returncode not in (0, 1):
        raise RuntimeError("Could not inspect owned process")
    return {line[1:] for line in result.stdout.splitlines() if line.startswith("n")}


@contextmanager
def foreground(name, args, work, env, ports):
    expected = {f"{LOCAL}:{port}" for port in ports}
    with (work / f"{name}.log").open("wb") as log:
        child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                 env=env, cwd=work, start_new_session=True)
        try:
            deadline = time.monotonic() + 45
            while child.poll() is None and time.monotonic() < deadline:
                opened = listeners(child.pid)
                # epmd always adds both loopback families on Darwin.
                if name == "epmd":
                    opened.discard("[::1]:" + str(EPMD))
                if opened - expected:
                    raise RuntimeError(f"{name} opened an unexpected listener")
                if opened == expected:
                    print(f"PASS {name} loopback only: {', '.join(sorted(opened))}", flush=True)
                    yield
                    if child.poll() is not None or listeners(child.pid) - ({"[::1]:" + str(EPMD)} if name == "epmd" else set()) != expected:
                        raise RuntimeError(f"{name} changed listeners during test")
                    return
                time.sleep(0.2)
            raise RuntimeError(f"{name} did not start (exit {child.poll()})")
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            print(f"Stopped owned {name}", flush=True)


def interrupted(signum, frame):
    raise SystemExit(128 + signum)


def main():
    if not __debug__:
        raise SystemExit("Do not run with Python optimization")
    os.umask(0o077)
    for key in list(os.environ):
        if key.startswith("OTEL_") or key in {"AMQP_URL", "DATABASE_URL", "REDIS_URL"}:
            del os.environ[key]
    os.environ.update(SYSTEM="inventory", OTEL_PROPAGATORS="tracecontext")
    import pika_probe

    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--run", action="store_true")
    parser.add_argument("--endpoint", choices=[pika_probe.test_http.DESTINATION])
    parser.add_argument("--root-http", action="store_true", help="Omit traceparent and verify HTTP roots")
    args = parser.parse_args()
    preflight()
    if args.check:
        print("PASS release digests, private paths, Python imports, free ports. Nothing started.")
        return
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    with tempfile.TemporaryDirectory(prefix="session-", dir=ROOT) as tmp:
        work = Path(tmp)
        secret = secrets.token_hex(32)
        env = settings(work, secret)
        epmd = [OTP / "bin/epmd", "-address", LOCAL, "-port", str(EPMD)]
        with foreground("epmd", epmd, work, env, [EPMD]):
            with foreground("RabbitMQ", [RABBIT / "sbin/rabbitmq-server"], work, env, [AMQP, DISTRIBUTION]):
                spans = pika_probe.run(AMQP, secret, args.root_http)
    print("PASS removed private runtime directory", flush=True)
    if args.endpoint:
        pika_probe.test_http.export(spans)


if __name__ == "__main__":
    main()
