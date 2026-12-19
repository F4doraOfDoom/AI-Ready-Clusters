"""Build separate MCP bindings from live OpenAPI specs in the isolated lab."""

import json
from library import ns, run, verify_owner
from approved import role, systems
from bindings import compile_system


def configure(conf):
    conf.update(backends=[])
    conf["outgoingAuth"]["default"]["tokenExchange"]["audience"] = "guitar-api"
    ag = conf["aggregation"]
    ag["tools"] = []
    ag["conflictResolutionConfig"]["priorityOrder"] = systems
    acl = conf["incomingAuth"]["authz"]["policies"] = []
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
        for name, operation in tools[system].items():
            method = operation["method"]
            if method == "GET":
                permit = '(principal in THVGroup::"AllReads" || (principal has claim_azp && principal.claim_azp == "human"))'
            else:
                permit = 'principal in THVGroup::"' + role(system, method) + '"'
            acl.append(
                f'permit(principal, action == Action::"call_tool", resource == Tool::"{name}") when {{ {permit} }};'
            )
        ag["tools"].append(dict(workload=system, filter=list(tools[system])))
        conf["backends"].append(
            dict(
                name=system,
                url=f"http://127.0.0.1:{8100 + i}/mcp",
                transport="streamable-http",
            )
        )
        print(system, "approved", list(tools[system]))
    return {
        "fixture.py": open("translate.py").read(),
        "bindings.json": json.dumps(tools),
    }


if __name__ == "__main__":
    verify_owner()
    from setup import build

    build(shop=True)
