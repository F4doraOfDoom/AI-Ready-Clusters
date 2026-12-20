# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["mcp==1.26.0", "httpx==0.29.0"]
# ///
"""Offline discovery tests. Replace the entire HTTP transport before running the CLI."""

import io
import json
import logging
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import check
import httpx

BASE = "https://mcp.uklisty.dev"
MCP = BASE + "/mcp"
RESOURCE = BASE + "/.well-known/oauth-protected-resource/mcp"
SERVER = BASE + "/.well-known/oauth-authorization-server/realms/agents"
ISSUER = BASE + "/realms/agents"
OIDC = ISSUER + "/protocol/openid-connect/"
REALM = 'Bearer realm="Guitar Co MCP"'
CHALLENGE = REALM + f', resource_metadata="{RESOURCE}"'
RESOURCE_DATA = {
    "resource": MCP,
    "authorization_servers": [ISSUER],
    "scopes_supported": ["openid"],
    "bearer_methods_supported": ["header"],
}
SERVER_DATA = {
    "issuer": ISSUER,
    "authorization_endpoint": OIDC + "auth",
    "token_endpoint": OIDC + "token",
    "jwks_uri": OIDC + "certs",
    "subject_types_supported": ["public", "pairwise"],
    "id_token_signing_alg_values_supported": ["RS256"],
    "authorization_response_iss_parameter_supported": True,
    "grant_types_supported": ["authorization_code", "refresh_token"],
    "response_types_supported": ["code"],
    "code_challenge_methods_supported": ["S256"],
    "token_endpoint_auth_methods_supported": ["none"],
    "scopes_supported": ["openid"],
}
EXPECTED = [("POST", MCP), ("GET", RESOURCE), ("GET", SERVER)]


def challenge(*values):
    headers = [("WWW-Authenticate", v) for v in values]
    return httpx.Response(401, headers=[*headers, ("Cache-Control", "no-store")])


def document(data):
    return httpx.Response(200, json=data)


class Discovery(unittest.TestCase):
    def exercise(self, *, replace=None, stop=3, success=False):
        responses = {
            MCP: challenge(CHALLENGE),
            RESOURCE: document(RESOURCE_DATA),
            SERVER: document(SERVER_DATA),
        }
        responses.update(replace or {})
        seen = []

        def respond(request):
            seen.append(
                (
                    request.method,
                    str(request.url),
                    "cookie" in request.headers,
                    "authorization" in request.headers,
                )
            )
            response = responses[str(request.url)]
            response.headers["set-cookie"] = "untrusted=discard; Path=/; Secure"
            return response

        original = httpx.AsyncClient

        def offline(**options):
            return original(transport=httpx.MockTransport(respond), **options)

        output = io.StringIO()
        flags = ["--anonymous"] if success else []
        previous = logging.root.manager.disable
        try:
            with (
                patch.object(httpx, "AsyncClient", offline),
                patch.object(sys, "argv", ["check.py", *flags]),
                patch.object(check.getpass, "getpass", return_value="") as prompt,
                patch.dict(os.environ),
                redirect_stdout(output),
                redirect_stderr(output),
            ):
                code = check.main()
        finally:
            logging.disable(previous)

        self.assertEqual(seen, [(method, url, False, False) for method, url in EXPECTED[:stop]])
        self.assertEqual(code, 0 if success else 1)
        prompt.assert_not_called()
        self.assertNotIn("https://", output.getvalue())

    def test_legacy_and_filtered_challenges(self):
        self.exercise(replace={MCP: challenge(REALM)}, stop=1, success=True)
        self.exercise(success=True)
        self.exercise(
            replace={
                MCP: challenge(f'Bearer resource_metadata="{RESOURCE}", realm="Guitar Co MCP"')
            },
            success=True,
        )

    def test_reject_unexpected_challenge_before_prompt(self):
        for invalid in (
            challenge(),
            challenge(REALM, CHALLENGE),
            challenge(REALM + ', realm="Guitar Co MCP"'),
            challenge(CHALLENGE + f', resource_metadata="{RESOURCE}"'),
            challenge('Bearer realm="other"'),
            challenge(f'Bearer resource_metadata="{RESOURCE}"'),
            challenge(CHALLENGE + ', scope="other"'),
            challenge(CHALLENGE.replace(RESOURCE, RESOURCE + "/")),
            challenge(CHALLENGE.replace(BASE, "https://other.invalid")),
            httpx.Response(401, headers={"WWW-Authenticate": CHALLENGE}),
            httpx.Response(200),
        ):
            with self.subTest(challenge=invalid.headers.get("WWW-Authenticate")):
                self.exercise(replace={MCP: invalid}, stop=1)

    def test_no_redirects_or_duplicate_json_fields(self):
        for count, url in enumerate((MCP, RESOURCE, SERVER), start=1):
            with self.subTest(url=url):
                self.exercise(
                    replace={url: httpx.Response(302, headers={"Location": MCP})}, stop=count
                )
        for count, url, fixture in ((2, RESOURCE, RESOURCE_DATA), (3, SERVER, SERVER_DATA)):
            key = next(iter(fixture))
            duplicate = '{"' + key + '":"other",' + json.dumps(fixture)[1:]
            response = httpx.Response(
                200, headers={"Content-Type": "application/json"}, text=duplicate
            )
            self.exercise(replace={url: response}, stop=count)

    def test_resource_is_bound_to_one_authorization_server(self):
        for change in (
            {"resource": MCP + "/"},
            {"authorization_servers": [ISSUER, BASE]},
            {"authorization_servers": [ISSUER + "/"]},
            {"scopes_supported": ["openid", "admin"]},
            {"bearer_methods_supported": ["query"]},
            {"registration_endpoint": BASE + "/register"},
        ):
            with self.subTest(change=change):
                self.exercise(replace={RESOURCE: document(RESOURCE_DATA | change)}, stop=2)

    def test_filtered_metadata_only(self):
        for change in (
            {"issuer": BASE},
            {"authorization_endpoint": OIDC + "login"},
            {"token_endpoint": "https://other.invalid/token"},
            {"jwks_uri": OIDC + "certs?alternate=1"},
            {"registration_endpoint": ISSUER + "/register"},
            {"grant_types_supported": ["authorization_code", "client_credentials"]},
            {"code_challenge_methods_supported": ["S256", "plain"]},
            {"authorization_response_iss_parameter_supported": False},
            {"id_token_signing_alg_values_supported": ["none"]},
        ):
            with self.subTest(change=change):
                self.exercise(replace={SERVER: document(SERVER_DATA | change)})


if __name__ == "__main__":
    unittest.main()
