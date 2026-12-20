# Outside-agent checks

[Codex walkthrough](../../README.md#start-here) · [Python client](check.py) · [Offline tests](test_check.py)

## What ran over public HTTPS

The client used the public hostname from the Mac hosting the lab. Requests crossed Cloudflare with normal TLS verification and no Cloudflare browser session. **A fresh Codex client on another network has not been verified.** The live environment and the repository’s disposable acceptance lab are separate.

| Check | Observed result |
| --- | --- |
| Anonymous request | HTTP 401 with the expected protected-resource metadata URL. Both discovery documents validated. |
| Codex CLI 0.179.0-alpha.5.1 and Chrome | A fresh profile completed authorization code login with PKCE S256 using the fixed loopback callback. The built-in MCP transport discovered six reads and returned six inventory rows. |
| Two real model turns | One Codex process, one ephemeral thread and one browser login. Each turn completed one `inventory_items` call with empty arguments. GC-01 had 3 units both times. The second result arrived 102 seconds after the first. Only the inventory tool was enabled for this check. |
| Token lifetime and rotation | A separate signed-token check verified a 90-second lifetime, issuer, audience, authorized client and reader membership. Refresh preserved the subject and rotated the refresh token. |
| Scoped refusal | A direct, inert reservation call returned HTTP 403. The fourth Catalog call in one minute hit a downstream 429 inside an MCP HTTP 200 tool error. |
| Existing workload bearer | Six reads, successful inventory and the same denied reservation after the cutover. |
| Other routes | The catalog root, admin, Registry, registration, account, other realm and neighboring paths still challenged signed-out requests through Access. Invalid clients, redirects, resources, plain PKCE and unapproved grants were rejected. |

The [terminal clip](reader.gif) shows a separate run of the native Codex transport check, with pauses adjusted for reading. It contains only the test’s post-login output. The two model turns were verified through Codex tool events. No model conversation, login fields or credentials were recorded.

## Reader setup

The dedicated Keycloak 26.8.3 realm accepts the pre-registered `guitar-codex` public client. Codex derives the [callback suffix](https://github.com/openai/codex/blob/main/codex-rs/rmcp-client/src/oauth_callback.rs) from the server URL. The tested callback is exactly `http://127.0.0.1:19975/callback/3nlSW6qNbn6i`. Use the URL and port in the [configuration](../../README.md#start-here) unchanged. Codex obtains the resource from discovery. Adding it a second time fails validation.

Enrollment is private. The hosted policy currently pins the verification reader in addition to checking the authorized client and reader group. An operator must review and enroll each additional reader and update the subject restrictions. Creating a directory account or joining Showroom Viewers grants no MCP access. The public client cannot register clients or request password, client-credentials or administrative grants.

ToolHive vMCP 0.81.0 verifies the reader token for `guitar-read-vmcp`. Cedar permits six reads. The private exchange issues a token for `guitar-read-api`. Envoy accepts only the corresponding six HTTP GET routes, meters the verified subject and checks a shared service ceiling. The workload issuer and its signing keys stay separate.

## Denial and quota checks

The [Python checker](check.py) uses MCP SDK 1.26.0 and HTTPX 0.29.0. It checks the challenge before prompting for a **separately issued** short-lived read bearer. It never extracts the Codex session. If you only have browser sign-in, use the [Codex walkthrough](../../README.md#start-here).

From a trusted terminal at the repository root, run **one** of the following checks. Keep tokens out of URLs, prompts to the model, shell history, files and logs.

```sh
uv run examples/outside-agent/check.py
```

This discovers the six tools, reads inventory and submits deliberately invalid arguments to the unlisted reservation name. Authorization must deny the request before execution. To include the quota test instead, use an idle test identity and wait for the hidden token prompt at the start of a fresh minute.

```sh
uv run examples/outside-agent/check.py --quota
```

The client expects three successes and a fourth result with `isError: true` and upstream error `429`. It makes no automatic retry. Other requests can consume capacity in that minute.

## Existing workload clients

Unattended agents need their own approved workload identity and private token provider. The reader login does not provision one. To retain bearer mode, use a different profile or an unused name. Have the provider supply a fresh token for the existing workload audience to the Codex process through `GUITAR_MCP_TOKEN`. Replace it and start a new process when it expires.

```sh
codex mcp add guitar_workload --url https://mcp.uklisty.dev/mcp --bearer-token-env-var GUITAR_MCP_TOKEN
codex
```

## Discovery and rollback

The checker accepts the original bare bearer challenge or the exact advertised metadata link. It validates the protected resource and sole issuer separately, checks the fixed endpoints and grants, rejects duplicate fields and refuses redirects. Run the offline tests without a demo account.

```sh
uv run examples/outside-agent/test_check.py
```

The release exposes only two discovery documents, four reader protocol routes and eleven fixed sign-in assets alongside `/mcp`. For rollback, the operator can withdraw those 17 exceptions, restore the prior bearer origin and its pinned CA, revoke reader sessions and repeat the bearer and neighboring-route checks. Keep the original issuer and workload authorization intact.
