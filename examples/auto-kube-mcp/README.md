# Auto-Kube-MCP

This optional lab turns approved FastAPI GET routes into MCP tools without changing application code. It runs independently of [Guitar Co](../../README.md#guitar-co) and the repository’s [acceptance test](../../README.md#test-this-repo).

![Opted-in Kubernetes Services and platform approvals feed a shared MCP adapter and read-only catalog](architecture.svg)

In this lab, a watcher tracks five named Services. The [weather Service](weather-service.yaml) opts in with port `http` and path `/openapi.json`. The adapter matches `GET /forecast` against [platform approvals](approvals.yaml) and publishes `weather__forecast` without changing FastAPI code.

Only reviewed GET routes with supported inputs qualify. Review each for side effects. Register new Services in [policy](policy.py) and [RBAC](rbac.yaml). The watcher restricts destinations and rejects redirects. This example lacks per-user authorization, application TLS and enforced egress isolation. Keep it private.

## Prerequisites

Use an existing disposable Lima K3s guest with a dedicated `fastapi-mcp-demo` namespace, Bash and Python 3.9+. The guest must be able to pull images and install Python packages. Use synthetic data only.

The external `labctl` wrapper must support `status` and `kubectl` against that guest. The default looks for `labctl` beside the repository directory. If yours is elsewhere, set `LABCTL` to its absolute path in each terminal. Never use your default kubeconfig or the private acceptance runner’s wrapper.

Start at the repository root. Run all subsequent commands in the example directory.

## Run and verify

```bash
cd examples/auto-kube-mcp
export LABCTL="${LABCTL:-$(cd ../../.. && pwd)/labctl}"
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
[the demo policy](#policy-updates-and-revocation) and check `./test.sh`.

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

The forward stays open on loopback. In a second terminal in the example directory

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18765/catalog
python3 codex_check.py
```

The optional check requires the Codex CLI in PATH and uses an isolated configuration. Expect six OK lines. Open http://127.0.0.1:18765/ to browse the read-only catalog. To register a persistent Codex connection, first check that the name is unused and confirm the change.

```sh
codex mcp add autokube --url http://127.0.0.1:18765/mcp
```

For a read-only phone preview, keep the forward open and run `python3 preview.py <Mac-Wi-Fi-IPv4>` with your private Wi-Fi address. Open the temporary link on the same /24. Use synthetic data on a trusted network only. The link uses plain HTTP. Never expose MCP or Kubernetes on the LAN.

## Policy updates and revocation

To restore the demo policy after an interrupted approval test, run this from the example directory with `LABCTL` pointing at the disposable lab wrapper.

```sh
"${LABCTL:-../../../labctl}" kubectl -n fastapi-mcp-demo apply -f - < approvals.yaml
```

Wait for ConfigMap projection and schema refresh before running `./test.sh` to verify restoration. An unhealthy kubelet can leave old approvals mounted. After withdrawing a rule, verify both the tool list and a direct call by its old name. In-flight requests cannot be recalled.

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
