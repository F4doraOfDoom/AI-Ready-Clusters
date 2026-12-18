# Running the garden experiment

Work from this repository root on the lab host. Use Bash, Python 3 and the
executable Lima wrapper at ../labctl (or set LABCTL to its absolute path).
Check that it targets the intended disposable K3s lab. Never use the host's
default kubeconfig. Reserve fastapi-mcp-demo and the names below exclusively
for this experiment. Keep all data synthetic and both Services ClusterIP.

## Run

```bash
./deploy.sh
./test.sh
./lifecycle.sh
```

Deployment creates the namespace if absent, applies the source ConfigMap,
scoped RBAC, annotated inventory Service and workloads through stdin and
waits for both rollouts. The guest needs image and package access. The tests
run inside the adapter container through the Service URL. They need no
public route, port forward, local SDK installation or cluster-wide operator.

Expect only get_item and list_items, Basil with 14 in stock, one result
for limit 1, and errors for the hidden GET, write stub, excessive limit and
invalid SKU path. In-memory policy tests challenge the gates separately.
The lifecycle test temporarily modifies and deletes the demo inventory
Service. Run it serially against the unmodified lab. It expects an empty
catalog and HTTP 404 for both direct MCP requests on each withdrawal,
then restores the Service from inventory-service.yaml and repeats the calls.
Rerun deploy.sh if interrupted.

## Inspect

```bash
labctl=${LABCTL:-../labctl}
"$labctl" kubectl -n fastapi-mcp-demo get deploy,svc,role,rolebinding
"$labctl" kubectl -n fastapi-mcp-demo get svc inventory -o yaml
"$labctl" kubectl -n fastapi-mcp-demo logs deploy/mcp-adapter -c watcher --tail=20
"$labctl" kubectl -n fastapi-mcp-demo exec deploy/mcp-adapter -c app -- python -c 'import httpx; print(httpx.get("http://mcp-adapter:8000/catalog").json())'
```

Both Deployments should show 1/1 ready. The catalog should contain inventory
at /mcp/inventory. A quiet watcher is normal. Health alone does not prove
discovery. Never dump the mounted service account credentials.

## Clean up

```bash
./cleanup.sh
```

This removes the two Deployments and Services, demo-source ConfigMap and
inventory-watcher ServiceAccount, Role and RoleBinding. It leaves the
namespace intact. Do not remove unrelated resources or configure ingress.
