# AI Ready Clusters

For “test this repo” run `./test-e2e` at the repository root. Follow the
[acceptance instructions](acceptance/AGENTS.md) for the pass criteria and
safety limits. The [shop](acceptance/shop/) contains application code and
the [tests](acceptance/tests/) cover offline contracts.

## Optional Auto-Kube-MCP experiment

Run the [Service discovery example](examples/auto-kube-mcp/README.md) only
when explicitly requested. It uses an existing disposable K3s guest and
an external lab wrapper. Its deploy, revocation and cleanup commands change
that guest. Never substitute a default kubeconfig or the acceptance runner.
