"""Short-lived LAN preview of two read-only routes. No generic proxy."""
import argparse
import http.client
import ipaddress
import json
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def fetch(*, page=False):
    path, expected = ("/", "text/html") if page else ("/catalog", "application/json")
    connection = http.client.HTTPConnection("127.0.0.1", 18765, timeout=3)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200 or response.headers.get_content_type() != expected:
            raise ValueError("Unexpected catalog response")
        body = response.read(131073)
        if len(body) > 131072 or response.length:
            raise ValueError("Oversized or incomplete response")
        return body
    finally:
        connection.close()


def read_catalog():
    data = json.loads(fetch())
    bindings, details = [], {}
    for b in data["bindings"]:
        names = [str(n) for n in b["tools"]]
        bindings.append({"name": str(b["name"]), "namespace": str(b["namespace"]),
                         "tools": names})
        for name in names:
            detail = data["details"][name]
            details[name] = {"summary": str(detail["summary"])[:150],
                             "inputs": [str(x) for x in detail["inputs"]]}
    return json.dumps({"bindings": bindings, "details": details}).encode()


class Preview(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never put the private preview URL in access logs.

    def setup(self):
        super().setup()
        self.connection.settimeout(4)

    def do_GET(self):
        host = self.headers.get("Host")
        if (host != self.server.authority or time.monotonic() >= self.server.deadline
                or ipaddress.ip_address(self.client_address[0]) not in self.server.network):
            self.send_error(404)
            return
        try:
            if self.path == self.server.prefix:
                body = fetch(page=True)
                mime = "text/html; charset=utf-8"
            elif self.path == self.server.prefix + "catalog":
                body = read_catalog()
                mime = "application/json"
            else:
                self.send_error(404)
                return
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address", type=ipaddress.IPv4Address, help="Mac private LAN IPv4")
    parser.add_argument("--minutes", type=int, choices=range(1, 16), default=10)
    args = parser.parse_args()
    if not any(args.address in network for network in PRIVATE):
        parser.error("Use the private IPv4 address of your LAN interface")
    try:
        fetch(page=True)
        read_catalog()
    except Exception:
        parser.error("Start ./forward.sh and verify the local catalog first")
    with ThreadingHTTPServer((str(args.address), 18766), Preview) as server:
        server.authority = f"{args.address}:18766"
        server.prefix = "/" + secrets.token_urlsafe(32) + "/"
        server.deadline = time.monotonic() + args.minutes * 60
        server.network = ipaddress.ip_network(f"{args.address}/24", strict=False)
        server.timeout = 0.5
        print(f"Read-only for {args.minutes} minutes on the same /24. Stop with Ctrl-C.")
        print(f"http://{server.authority}{server.prefix}", flush=True)
        try:
            while time.monotonic() < server.deadline:
                server.handle_request()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
