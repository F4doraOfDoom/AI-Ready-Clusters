"""Check the local demo through Codex CLI's app-server without a model request."""
import json
import os
import signal
import subprocess
import tempfile
from pathlib import Path

URL = "http://127.0.0.1:18765/mcp"
CASES = {
    "inventory__get_item": ({"sku": "basil"}, "in_stock", 14),
    "inventory__list_items": ({"limit": 1}, "items", [{"name": "Basil", "in_stock": 14}]),
    "nursery__list_items": ({"limit": 1}, "seedlings", ["rosemary"]),
    "orders__get_order": ({"order_id": "demo-1"}, "status", "ready"),
    "metrics__read_metrics": ({}, "soil_moisture_percent", 56),
    "weather__forecast": ({}, "celsius", 23),
}


def rpc(process, method, params, number=None):
    message = {"method": method, "params": params}
    if number is not None:
        message["id"] = number
    process.stdin.write(json.dumps(message) + "\n")
    process.stdin.flush()
    if number is None:
        return
    for line in process.stdout:
        reply = json.loads(line)
        if reply.get("id") == number:
            if "error" in reply:
                raise RuntimeError(reply["error"]["message"])
            return reply["result"]
    raise RuntimeError("Codex app-server closed unexpectedly")


def verify(process, folder):
    rpc(process, "initialize", {"clientInfo": {"name": "garden-check", "version": "1"},
                                "capabilities": {"experimentalApi": True}}, 1)
    rpc(process, "initialized", {})
    thread = rpc(process, "thread/start", {"ephemeral": True, "cwd": folder,
                 "sandbox": "read-only", "approvalPolicy": "never"}, 2)["thread"]["id"]
    status = rpc(process, "mcpServerStatus/list", {"threadId": thread}, 3)
    tools = next(s["tools"] for s in status["data"] if s["name"] == "autokube")
    if set(tools) != set(CASES):
        raise RuntimeError(f"Unexpected tools: {sorted(tools)}. Check the forward and catalog.")
    for i, (name, (args, key, expected)) in enumerate(CASES.items(), 4):
        result = rpc(process, "mcpServer/tool/call", {"threadId": thread,
                     "server": "autokube", "tool": name, "arguments": args}, i)
        if result.get("isError") or result["structuredContent"][key] != expected:
            raise RuntimeError(f"Unexpected response for {name}")
        print(name, "OK")


def timeout(*_):
    raise TimeoutError("Timed out waiting for Codex")


def main():
    signal.signal(signal.SIGALRM, timeout)
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder) / "codex"
        home.mkdir()
        env = dict(os.environ, CODEX_HOME=str(home))
        subprocess.run(["codex", "mcp", "add", "autokube", "--url", URL],
                       cwd=folder, env=env, check=True, timeout=15)
        with subprocess.Popen(["codex", "app-server"], cwd=folder, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as p:
            try:
                signal.alarm(60)
                verify(p, folder)
            finally:
                signal.alarm(0)
                p.terminate()
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()


if __name__ == "__main__":
    main()
