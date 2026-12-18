# AI Ready Clusters

For “test this repo” run `./test-e2e` at the root. See [acceptance instructions](acceptance/AGENTS.md). Use the original steps below only for an explicit Service discovery experiment.

## Optional Auto-Kube-MCP experiment

Use a disposable Lima K3s lab, Bash, Python 3.9+ and a dedicated
`fastapi-mcp-demo` namespace. Only synthetic data is allowed. Run from
the repository root. Set LABCTL to the absolute path of the lab wrapper
in each terminal if it is not at ../labctl. Use no host default kubeconfig.
The guest must be able to pull images and install Python packages.

## Run and verify

```bash
export LABCTL="${LABCTL:-$(cd .. && pwd)/labctl}"
"$LABCTL" status
./deploy.sh
./test.sh
./approval_test.sh
./lifecycle.sh
```

Deployment streams an explicit ConfigMap and manifests over stdin into
the guest. It renders five separate FastAPI Deployments from the inventory
template in lab.yaml plus one adapter Deployment. Source changes trigger
rollouts. Wait for all six Deployments. The tests use an in-cluster MCP
SDK client. Expect exactly five active bindings and six namespaced tools.
Both list_items schemas must keep their own limits. All positive calls
must match synthetic fixtures. Invalid inputs, hidden GETs, the write
stub and out-of-policy operations must fail.

Keep the five example apps free of MCP annotations and custom operation
IDs. The Service owner opts in, while only the platform owner should
edit approvals.yaml. Apply the demo policy only in the reserved namespace.
The watcher Role does not grant approval edits. A deploy reapplies the demo
policy. Do not run tests alongside other policy changes.

Run approval_test.sh with the default policy. It removes GET /items/{sku}
from platform-approvals while leaving the Service opted in. Expect five
Services, five tools, a denied cached inventory__get_item call and a live
inventory__list_items call. It restores all six tools and checks Pod UIDs.
Each policy projection may take minutes. If interrupted, reapply
approvals.yaml with the command in README.md and check ./test.sh.

Run lifecycle.sh serially on this unmodified lab. It removes each required
inventory annotation, sets a disallowed URL and deletes the example Service.
Each time, the catalog and tools/list must shrink to four Services and
four tools. Both cached inventory calls must fail and the remaining four
tools must return correct data at the same /mcp URL. The script restores
the Service and checks recovery. If interrupted, rerun ./deploy.sh.

## Inspect and connect

```bash
"$LABCTL" kubectl -n fastapi-mcp-demo get deploy,svc,role,rolebinding
"$LABCTL" kubectl -n fastapi-mcp-demo get svc inventory -o yaml
"$LABCTL" kubectl -n fastapi-mcp-demo logs deploy/mcp-adapter -c watcher --tail=20
./forward.sh
```

The forward stays open on loopback. In a second terminal in the checkout

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18765/catalog
python3 codex_check.py
```

The optional check requires Codex CLI in PATH. Expect six OK lines.
It uses an isolated configuration. With approval for a persistent
registration, use the single command in README.md. Open
http://127.0.0.1:18765/ for search and expandable tool details. Only
preview.py may provide a temporary private LAN viewer. Never forward
MCP or the Kubernetes API to a LAN or public address.

## Clean up

Stop the preview and port forward with Ctrl-C in their terminals.
If you added the persistent registration, run `codex mcp remove autokube`.
Then run

```bash
./cleanup.sh
"$LABCTL" kubectl -n fastapi-mcp-demo get deploy,svc,role,rolebinding
```

Cleanup removes only the demo's six Deployments, six Services, demo-source
and platform-approvals ConfigMaps and inventory-watcher ServiceAccount, Role and RoleBinding.
Keep the namespace and unrelated resources intact. Never commit lab
configuration, private paths, personal data or credentials.
