"""GitHub App installation client for publishing course report reviews."""

import asyncio
import base64
import json
import os
import subprocess
import time

import httpx


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def app_jwt() -> str:
    now = int(time.time())
    claims = {"iss": os.environ["GITHUB_APP_ID"], "iat": now - 60, "exp": now + 480}
    payload = encode(b'{"alg":"RS256","typ":"JWT"}') + "." + encode(json.dumps(claims).encode())
    signature = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", os.environ["GITHUB_APP_PRIVATE_KEY_PATH"]],
        input=payload.encode("ascii"),
        capture_output=True,
        check=True,
        timeout=10,
    ).stdout
    return payload + "." + encode(signature)


async def installation_client() -> httpx.AsyncClient:
    app_token = await asyncio.to_thread(app_jwt)
    installation = int(os.environ["GITHUB_INSTALLATION_ID"])
    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=20) as client:
        res = await client.post(
            f"/app/installations/{installation}/access_tokens",
            headers={"Authorization": f"Bearer {app_token}"},
            json={
                "repositories": [os.environ["FVA_BOT_REPO"].split("/")[1]],
                "permissions": {"pull_requests": "write", "contents": "read"},
            },
        )
        res.raise_for_status()
        token = res.json()["token"]
    return httpx.AsyncClient(
        base_url="https://api.github.com/repos/" + os.environ["FVA_BOT_REPO"] + "/",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
