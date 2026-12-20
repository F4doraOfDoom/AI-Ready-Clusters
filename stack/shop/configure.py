"""Build separate MCP bindings from live OpenAPI specs in the isolated lab."""

import json
from library import ns, run, verify_owner
from approved import systems
from cedar_permissions import compile_permissions
from bindings import compile_system


def configure(conf):
    conf.update(backends=[])
    conf["outgoingAuth"]["default"]["tokenExchange"]["audience"] = "guitar-api"
    ag = conf["aggregation"]
    ag["tools"] = []
    ag["conflictResolutionConfig"]["priorityOrder"] = systems
    tools = {}
    for i, system in enumerate(systems):
        # The application pod reads its own standard /openapi.json over loopback.
        src = "import http.client;c=http.client.HTTPConnection('127.0.0.1',8000,timeout=4);c.request('GET','/openapi.json');r=c.getresponse();assert r.status==200;print(r.read(1048576).decode())"
        spec = json.loads(
            run(
                "exec",
                "deploy/guitar-" + system,
                "-c",
                "app",
                "--",
                "python",
                "-c",
                src,
                ns=ns,
            )
        )
        tools[system] = compile_system(system, spec)
        ag["tools"].append(dict(workload=system, filter=list(tools[system])))
        conf["backends"].append(
            dict(
                name=system,
                url=f"http://127.0.0.1:{8100 + i}/mcp",
                transport="streamable-http",
            )
        )
        print(system, "approved", list(tools[system]))
    conf["incomingAuth"]["authz"]["policies"] = compile_permissions({
        name: operation["method"]
        for backend in tools.values()
        for name, operation in backend.items()
    })
    return {
        "fixture.py": open("translate.py").read(),
        "bindings.json": json.dumps(tools),
    }


if __name__ == "__main__":
    verify_owner()
    from setup import build

    build(shop=True)
