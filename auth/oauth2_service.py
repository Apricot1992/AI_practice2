import logging
from typing import Optional

import httpx
from fastapi import HTTPException
from mcp.server.auth.provider import AccessToken, TokenVerifier

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)



class IntrospectionTokenVerifier(TokenVerifier):
    def __init__(
        self,
        introspection_endpoint: str,
        oauth_client_id: str,
        oauth_client_secret: str,
    ):
        self.introspection_endpoint = introspection_endpoint
        self.oauth_client_id = oauth_client_id
        self.oauth_client_secret = oauth_client_secret

    async def verify_token(self, token: str) -> Optional[AccessToken]:
        logger.debug(f"Verifying token via introspection endpoint: {token}")
        user_info_header = {
            "Content-Type": "application/x-www-form-urlencoded"
        }

        data = {
            "token": token
        }

        async with httpx.AsyncClient() as client:
            try:
                introspection_resp = await client.post(
                    self.introspection_endpoint,
                    headers=user_info_header,
                    data=data,
                    auth=httpx.BasicAuth(self.oauth_client_id, self.oauth_client_secret),
                )

                if introspection_resp.status_code != 200:
                    logger.info(f"Token introspection returned status {introspection_resp.status_code}")
                    return None

                data = introspection_resp.json()
                logger.debug(f"Successfully authenticated user !")
                return AccessToken(
                    token=token,
                    client_id=data.get("client_id", "unknown"),
                    scopes=data.get("scope", "").split() if data.get("scope") else [],
                    expires_at=data.get("exp"),
                    resource=data.get("aud"),  # Include resource in token
                )
            except HTTPException as e:
                logger.error("Pingfed token introspection failure.", e)