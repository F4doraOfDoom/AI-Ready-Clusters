# Read-only Guitar Co origin

This optional release uses the same storefront, six original illustrations and synthetic seed records as [the interactive shop](../README.md#guitar-co). It has no connection to the test VM. Later employee edits and reservations stay in the private lab. The release contains no employee code, identity service, database connection or MCP endpoint. The default test never deploys it.

A dedicated K3s guest passed private TLS and Chrome checks. A separately operated deployment passed external HTTPS checks through an existing tunnel. Rendering these manifests does not publish DNS or create a tunnel. A physical phone was not part of the automated checks.

## Render and review

Use a trusted checkout, Python 3.12 and PyYAML 6.0.3. The renderer prints YAML only. Inspect the assets and product data before treating them as public.

```sh
cd acceptance/storefront
uv run --no-project --python 3.12 --with pyyaml==6.0.3 python release.py shop.example.test > release.yaml
```

For staging, use an isolated K3s cluster with NetworkPolicy enforcement, Gateway API, Envoy Gateway v1.10.1, and an accepted `eg-private` GatewayClass backed by a ClusterIP EnvoyProxy. Its parameters reference the `private` EnvoyProxy in `envoy-gateway-system`. Apply [the class manifest](../../stack/envoy/base.yaml) with that explicit namespace only on a dedicated cluster. Keep the controller and gateway separate from any administrative or employee workloads. The tested origin used a single Envoy replica. The acceptance suite uses two for its quota experiment.

Provision a `kubernetes.io/tls` Secret named `shop-origin` in that namespace for the exact chosen hostname. Keep private keys outside this checkout. Apply the reviewed manifest with an explicitly selected dedicated context. Verify the Gateway is Programmed, the route is Accepted and ResolvedRefs, and only that route is attached. There must be no other routes in this cluster.

The single HTTPS listener on port 8443 allows 16 GETs. They are the homepage, six product URLs, one product JSON response, CSS, JavaScript and six SVGs. NGINX also checks Host, method and request target against fixed files. NetworkPolicy admits the gateway to port 8080 and denies all backend egress. The static container runs without a service account token and has a read-only root filesystem.

## Verify the private origin

Relay only loopback TCP port 18779 to the Envoy Service on port 8443. The staged guest used systemd socket activation and a Lima loopback forward. Never relay to the employee preview or issuer. The test requires the origin CA certificate and Chrome. Supply the actual name selected at render time.

```sh
uv run --no-project --python 3.12 --with pyyaml==6.0.3 --with playwright==1.58.0 python verify.py shop.example.test /path/to/origin-ca.pem --screenshots evidence
```

The client connects to loopback, verifies TLS with the supplied CA and sends the specified hostname for both SNI and Host. The browser check routes each request through this verifier. It covers desktop and phone-width rendering, search, saved items after reload, product pages and back navigation. Separate checks compare exact asset bytes and MIME types, reject unsupported methods and confirm administrative and employee routes are absent. Browser-native public trust and a physical phone require separate verification.

An optional Cloudflare Tunnel would need a separately authorized hostname and edge HTTPS, verified origin TLS with the correct SNI, Host and CA pool, and terminal denial for every unmatched request. No external route is created here. Keep TLS verification enabled.

## Roll back

Withdraw any external hostname first. Remove just this origin’s HTTPRoute to stop serving. For a previous release, reapply its reviewed manifest and verify the Deployment uses the previous digest-named immutable ConfigMap. Remove superseded ConfigMaps only after confirming no running pod or rollback needs them. Leave other services and GatewayClasses untouched.
