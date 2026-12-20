# Outside-agent checks

[Public walkthrough](../../README.md#start-here) · [Python client](check.py)

## Public bearer endpoint

The check uses MCP SDK 1.26.0 with HTTPX 0.29.0. It sends MCP requests only to `https://mcp.uklisty.dev/mcp`, verifies TLS, ignores proxy settings, refuses redirects and strips cookies. It checks the bearer challenge before asking for a credential. Use a trusted terminal with hidden input. There is no token flag, login link or token printout.

| Client check | Observed on the public HTTPS route |
| --- | --- |
| No credential | HTTP 401 with a bearer challenge |
| Codex CLI 0.179.0-alpha.5.1, built-in MCP client | Six approved reads and six inventory rows, including GC-01 |
| Codex model turn with only `inventory_items` enabled | One completed MCP tool event. Its GC-01 stock count matched the model’s answer of 3. |
| SDK requests an unlisted reservation with deliberately invalid arguments | HTTP 403 before a reservation can be made |
| SDK makes four consecutive Catalog calls in one minute | Three reads succeed. The fourth returns a downstream 429 inside an HTTP 200 MCP tool error. |

The tests used the public hostname from the host Mac with a privately issued read token. They crossed the Cloudflare edge without a browser session. An isolated CLI transport check listed all six reads. A separate ephemeral model turn used the Mac’s existing Codex sign-in with only the inventory tool available. A fresh client on another network remains unverified.

## Discovery checks

The anonymous check accepts the existing bearer challenge. If a metadata link is present, it must identify the exact protected resource document under `/.well-known/oauth-protected-resource/mcp`. The client checks the resource and its sole issuer separately. It then checks the issuer document under `/.well-known/oauth-authorization-server/realms/agents` against fixed endpoint, grant, scope and PKCE expectations. It never follows an arbitrary URL from the server. These discovery paths still redirect to Cloudflare Access on the public deployment.

From the repo root, run the [offline tests](test_check.py) with no account or network requests to the demo.

```sh
uv run examples/outside-agent/test_check.py
```

The tests cover both challenge forms, duplicate parameters and JSON keys, redirect rejection, an incorrect resource, an unexpected issuer and unwanted registration or grant capabilities. Invalid discovery must stop before the credential prompt.

## Private browser test

The sign-in test ran separately on loopback in a disposable K3s namespace. It used Keycloak 26.8.3, ToolHive vMCP 0.81.0, the installed Codex build above, Chrome, one Envoy API proxy, Rate Limit Service and Redis. One loopback server ran the six repository FastAPI read handlers against seeded, in-memory test data. This was a focused authentication and tool test. It did not exercise durable orders or public OAuth.

1. ToolHive returned a bearer challenge with a protected-resource metadata URL. Its metadata identified the authorization server. A private ingress served filtered Keycloak metadata and accepted only the pre-registered public client, exact callback, code flow and rotating refresh grant. It excluded registration and administration.
2. Codex issued the authorization request. A named reader signed in through Chrome. The authorization response returned to Codex’s loopback listener. Keycloak required PKCE S256. The test validated the token signature, issuer, `vmcp` audience, client and reader membership.
3. Cedar matched the reader group and authorized client. Codex discovered the six reads, retrieved inventory and reached the same Catalog limit. A direct call using the same session for the unlisted reservation returned 403.
4. In the final run, inventory reads on the same Codex thread were 92 seconds apart. Codex redeemed its refresh token once. A different access token with the same subject and a rotated refresh token arrived. The second read succeeded in the original Codex thread with one browser authorization in total.

The test rejected alternate clients, redirect URIs, mismatched resources when supplied and plain PKCE. The browser client has no service account or password grant. An explicit audience mapper scoped the token. The ingress checked the resource parameter when present. The issuer used a fixed audience and the gateway verified it independently.

## Private release preflight

The release candidate uses a dedicated Keycloak realm, a pre-registered public client and its own audience. Its signing keys are independent of the workload issuer. Only the six read bindings are installed. The reader gateway exchanges for an API-specific token. A separate Envoy listener checks the reader identity and allowed HTTP paths. A reader-specific quota uses the signed subject and shares the service ceiling with existing callers.

A 390-pixel Chrome test completed the real login form, returned to the exact loopback callback and exchanged and rotated credentials through the certificate-verified private origin. A separate SDK run against that origin reached the running shop. It listed six tools, read inventory, received 403 for the direct reservation and saw the fourth Catalog read limited. The prior workload identity also retained read access. The checker accepted the staged discovery documents. No public OAuth rollout is implied by these tests.

## Before calling remote sign-in ready

- Verify the exact discovery, dedicated login, token, signing-key and required asset routes over public HTTPS. Keep registration, other realms, impersonation, administrative paths and ToolHive Registry private. Recheck the existing bearer clients and protected neighbors.
- Confirm the exact callback for the installed build. Codex derives a [server-specific callback suffix](https://github.com/openai/codex/blob/main/codex-rs/rmcp-client/src/oauth_callback.rs) from the MCP URL. Use one fixed loopback port, no wildcard redirects and a single resource parameter.
- From a fresh client on a separate network, confirm a model-backed inventory read, a denied write and a downstream quota response. Wait past access expiry and verify a second tool-backed read on the same thread with one sign-in. Check that disabling the reader prevents new grants.
- To roll back, withdraw the new public path exceptions, restore the original bearer origin and revoke reader sessions. Remove only reader-specific gateway and quota additions and repeat the existing bearer checks.
