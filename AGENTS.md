# AI Ready Clusters

## Private Guitar Co application

Start with the [deployment guide](stack/README.md) and [shop source](stack/shop/).
To prepare a release, use Python 3.12 with PyYAML 6.0.3. From the repository
root run `./deploy --output ../guitar-release` with a new output directory.
The command renders the shop, stores and private MCP workload offline. Keep generated files private.

Applying resources to a live cluster, changing credentials or configuring
Keycloak, MCP or Envoy requires separate authorization. Never reuse disposable
lab credentials, signing keys or public demo logins for the application.

## Acceptance tests

For “test this repo” run `./test-e2e` at the repository root. It exercises
the shared shop workloads in a disposable Lima K3s VM. Follow the
[acceptance instructions](acceptance/AGENTS.md) for pass criteria and the
[lab guide](acceptance/README.md) for prerequisites and cleanup.
For [offline contract tests](acceptance/tests/) run
`(cd acceptance && python3 -m unittest discover -s tests)`.

## Optional Auto-Kube-MCP experiment

Run the [Service discovery example](examples/auto-kube-mcp/README.md) only
when explicitly requested. It uses an existing disposable K3s guest and
an external lab wrapper. Its deploy, revocation and cleanup commands change
that guest. Never substitute a default kubeconfig or the acceptance runner.
