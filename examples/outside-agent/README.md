# Outside-agent checks

[Public walkthrough](../../README.md#start-here) · [Python client](check.py)

## Public bearer endpoint

The check uses MCP SDK 1.26.0 with HTTPX 0.29.0. It targets only `https://mcp.uklisty.dev/mcp`, verifies TLS, ignores proxy settings, refuses redirects and strips cookies. It checks the bearer challenge before asking for a credential. Use a trusted terminal with hidden input. There is no token flag, login link or token printout.

| Client check | Observed on the public HTTPS route |
| --- | --- |
| No credential | HTTP 401 with a bearer challenge |
| Codex CLI 0.179.0-alpha.5.1, built-in MCP client | Six approved reads and six inventory rows, including GC-01 |
| SDK requests an unlisted reservation with deliberately invalid arguments | HTTP 403 before a reservation can be made |
| SDK makes four consecutive Catalog calls in one minute | Three reads succeed. The fourth returns a downstream 429 inside an HTTP 200 MCP tool error. |

The public metadata, registration, admin, trailing-slash MCP and Registry checks redirected to Cloudflare Access. The authenticated tests used the public hostname from the host Mac with a privately issued read token. They crossed the Cloudflare edge without a browser session. A separate network and a hosted Codex agent remain unverified. The Codex test used the installed CLI’s app-server transport directly, with an isolated configuration and no model turn. The prompt in the walkthrough is an example.

## Private browser test

The sign-in test ran separately on loopback in a disposable K3s namespace. It used Keycloak 26.8.3, ToolHive vMCP 0.81.0, the installed Codex build above, Chrome, one Envoy API proxy, Rate Limit Service and Redis. One loopback server ran the six repository FastAPI read handlers against seeded, in-memory test data. This was a focused authentication and tool test. It did not exercise durable orders or public OAuth.

1. ToolHive returned a bearer challenge with a protected-resource metadata URL. Its metadata identified the authorization server. A private ingress served filtered Keycloak metadata and accepted only the pre-registered public client, exact callback, code flow and rotating refresh grant. It excluded registration and administration.
2. Codex issued the authorization request. A named reader signed in through Chrome. The authorization response returned to Codex’s loopback listener. Keycloak required PKCE S256. The test validated the token signature, issuer, `vmcp` audience, client and reader membership.
3. Cedar matched the reader group and authorized client. Codex discovered the six reads, retrieved inventory and reached the same Catalog limit. A direct call using the same session for the unlisted reservation returned 403.
4. In the final run, inventory reads on the same Codex thread were 92 seconds apart. Codex redeemed its refresh token once. A different access token with the same subject and a rotated refresh token arrived. The second read succeeded in the original Codex thread with one browser authorization in total.

The test rejected alternate clients, redirect URIs, mismatched resources when supplied and plain PKCE. The browser client has no service account or password grant. An explicit audience mapper scoped the token. The ingress checked the resource parameter when present. The issuer used a fixed audience and the gateway verified it independently.

## Before enabling browser sign-in outside the lab

This requires a separate reviewed release. The live bearer endpoint has no public authorization server. Running `codex mcp login` against it today cannot complete the private flow.

- Expose only the exact protected-resource metadata URL and approved authorization-server metadata, browser login, theme assets, token and signing-key paths over HTTPS. Keep dynamic registration, admin, impersonation, exchange and Registry endpoints private. Reject noncanonical paths, competing parameters, unrelated clients and other audiences.
- Register the exact callback for the selected Codex build and public resource. The tested build derives a [server-specific callback suffix](https://github.com/openai/codex/blob/main/codex-rs/rmcp-client/src/oauth_callback.rs) from the MCP URL. Pin a loopback port and verify the resulting URL again after any change. Do not use wildcard redirects. In this test, adding an explicit resource alongside discovery duplicated the resource parameter.
- Preserve existing bearer clients. Restrict the new issuer, audience, client and reader membership at ingress and vMCP. Exchange for an API-only token and retain stable per-caller and shared quotas. Keep slots for unattended agents separate from human subjects.
- Repeat the browser, denied-write, expiry and quota checks from an independent network. Validate account removal, session termination and failure behavior. To roll back, close the new paths, revoke the client sessions, restore the original issuer and policy allowlists, then recheck the existing bearer route.
