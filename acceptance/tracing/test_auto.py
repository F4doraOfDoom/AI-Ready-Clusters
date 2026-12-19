"""Offline check of Python startup injection in the six Guitar Co FastAPI apps.

Run from acceptance with python -m unittest tracing.test_auto -v. This checks
real HTTP rejection before routing, without Kubernetes, lifespan workers or DBs.
"""

import socket
import subprocess
import sys
import time
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from uuid import uuid4

from shop import approved

SHOP = Path(__file__).resolve().parents[1] / "shop"
LOCAL = "127.0.0.1"
PACKAGES = (
    "fastapi", "uvicorn", "pika", "psycopg", "redis", "PyJWT", "PyYAML",
    "opentelemetry-distro", "opentelemetry-exporter-otlp-proto-http",
    "opentelemetry-instrumentation-fastapi", "opentelemetry-instrumentation-pika",
)

# The parent lends a bound loopback socket to eliminate port selection races.
# Python must have loaded the real agent before the first application import.
CHILD = """
import os, socket, sys
assert 'sitecustomize' in sys.modules
import uvicorn, services
assert services.app.title == 'Guitar Co ' + os.environ['SYSTEM']
config = uvicorn.Config(services.app, lifespan='off', ws='none', proxy_headers=False,
                        access_log=False, log_level='error')
uvicorn.Server(config).run(sockets=[socket.socket(fileno=int(sys.argv[1]))])
"""


class Receiver(BaseHTTPRequestHandler):
    """Keep only server spans and a service label in the test process."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
        from opentelemetry.proto.trace.v1.trace_pb2 import Span

        size = int(self.headers.get("Content-Length", 0))
        if self.path != "/v1/traces" or not 0 < size <= 65536:
            self.send_error(400)
            return
        data = ExportTraceServiceRequest.FromString(self.rfile.read(size))
        for batch in data.resource_spans:
            service = next(a.value.string_value for a in batch.resource.attributes if a.key == "service.name")
            for library in batch.scope_spans:
                for span in library.spans:
                    if span.kind == Span.SPAN_KIND_SERVER:
                        self.server.received.append((service, span))
        self.send_response(200)
        self.send_header("Content-Type", "application/x-protobuf")
        self.send_header("Content-Length", "0")
        self.end_headers()


def reject(port, child, route, headers):
    deadline = time.monotonic() + 10
    while child.poll() is None and time.monotonic() < deadline:
        conn = HTTPConnection(LOCAL, port, timeout=3)
        try:
            conn.request("POST", route, headers=headers)
            response = conn.getresponse()
            return response.status, response.getheader("X-Correlation-ID")
        except ConnectionRefusedError:
            time.sleep(0.05)
        finally:
            conn.close()
    raise RuntimeError(f"FastAPI startup failed (exit {child.poll()})")


class AutoStartup(unittest.TestCase):
    def test_services(self):
        try:
            for name in PACKAGES:
                distribution(name)
        except PackageNotFoundError as exc:
            self.skipTest(f"Optional injection test requires {exc.name}")
        import yaml

        agent = distribution("opentelemetry-instrumentation").locate_file(
            "opentelemetry/instrumentation/auto_instrumentation"
        )
        self.assertTrue((agent / "sitecustomize.py").is_file())
        docs = yaml.safe_load_all(Path(__file__).with_name("admission.yaml").read_text())
        spec = next(doc["spec"] for doc in docs if doc["kind"] == "Instrumentation")
        env = {entry["name"]: entry["value"] for entry in spec["python"]["env"]}
        self.assertEqual(len(approved.systems), 6)
        for system in approved.systems:
            with self.subTest(system=system), HTTPServer((LOCAL, 0), Receiver) as receiver:
                receiver.received = []
                receiver.timeout = 6
                # Use a clean environment. No inherited providers, proxies or credentials.
                config = dict(env, SYSTEM=system, PYTHONPATH=str(agent), PYTHONNOUSERSITE="1",
                              OTEL_PROPAGATORS="tracecontext",
                              OTEL_SERVICE_NAME=env["OTEL_SERVICE_NAME"].replace("$(SYSTEM)", system),
                              OTEL_EXPORTER_OTLP_ENDPOINT=f"http://{LOCAL}:{receiver.server_port}")
                self.check_app(system, receiver, config)

    def check_app(self, system, receiver, config):
        tid, pid, cid = uuid4().hex, uuid4().hex[:16], str(uuid4())
        headers = {"traceparent": f"00-{tid}-{pid}-01", "x-correlation-id": cid}
        # Even read-only Catalog and Fulfillment reject anonymous POSTs at the boundary.
        route = "/" + approved.writes.get(system, [approved.reads[system]])[0]
        with socket.socket() as sock:
            sock.bind((LOCAL, 0))
            port = sock.getsockname()[1]
            child = subprocess.Popen(
                [sys.executable, "-B", "-c", CHILD, str(sock.fileno())], cwd=SHOP,
                pass_fds=(sock.fileno(),), env=config, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        try:
            self.assertEqual(reject(port, child, route, headers), (403, cid))
            receiver.handle_request()
        finally:
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                self.fail("Uvicorn did not shut down")
        self.assertEqual(len(receiver.received), 1)
        service, span = receiver.received[0]
        self.assertEqual(service, "guitar-" + system)
        self.assertEqual(span.trace_id.hex(), tid)
        self.assertEqual(span.parent_span_id.hex(), pid)
        attrs = {a.key: a.value for a in span.attributes}
        self.assertEqual(attrs["http.status_code"].int_value, 403)
        captured = attrs["http.request.header.x_correlation_id"].array_value.values
        self.assertEqual([v.string_value for v in captured], [cid])


if __name__ == "__main__":
    unittest.main()
