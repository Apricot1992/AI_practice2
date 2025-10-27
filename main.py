import logging
import os
import asyncio
import datetime
import json
from typing import Optional

from pythonjsonlogger import jsonlogger
from pythonjsonlogger.json import JsonFormatter

import uvicorn
from mcp.server.fastmcp import FastMCP
# from mcp.server.auth.settings import AuthSettings
# from pydantic import AnyHttpUrl
import httpx
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from auth.oauth2_service import IntrospectionTokenVerifier
from context_vars import auth_token_context_var
from settings import Settings

# Global settings instance
settings = Settings()

'''
token_verifier = IntrospectionTokenVerifier(
 introspection_endpoint=settings.pingfed_uri+"as/introspect.oauth2",
 oauth_client_id=settings.oauth_client_id,
 oauth_client_secret=settings.oauth_client_secret,
)
'''


def build_auth_headers():
    """Build authentication headers, preferring bearer token from request over API key"""
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json"
    }

    # Try to get token from context variable (from incoming request)
    try:
        token = auth_token_context_var.get()
    if token and token.strip():
        headers["Authorization"] = f"Bearer {token}"
    return headers
    except LookupError:
    # Context variable not set - this is normal for requests without tokens
    pass

    # Fall back to API key if no token is available
    if settings.api_key and settings.api_key.strip():
        headers["x-api-key"] = settings.api_key

    return headers


mcp = FastMCP(
    name="TFO MCP Server",
    instance_path="MCP server that exposes TFO consumer APIs as tools",
    stateless_http=True,
    # token_verifier=token_verifier,
    # auth=AuthSettings(
    # issuer_url=AnyHttpUrl(settings.pingfed_uri),
    # required_scopes=["openid"],
    # resource_server_url=AnyHttpUrl(settings.pingfed_uri+"/as/introspect.oauth2"),
    # )
)


class CaptureTokenMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        auth_token = request.headers.get("authorization")

    if auth_token:
        token = auth_token.replace("Bearer ", "")
    auth_token_context_var.set(token)

    response = await call_next(request)
    return response


async def health(request):
    return PlainTextResponse("OK")


@mcp.tool("tfo_deploy_details")
async def tfo_deploy_details(
        deploy_id: str
):
    """Get the deploy details for a given TFO deployment using deploy ID"""

    url = f"{settings.consumer_base_url}/admin/deploys/{deploy_id}"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()
    return data
    except Exception as e:
    logging.error(e)
    raise e


@mcp.tool("tfo_module_detail")
async def tfo_module_detail(module_id: str):
    """Get the details of a TFO module using its ID"""

    url = f"{settings.consumer_base_url}/admin/module/{module_id}"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()

    return data
    except Exception as e:
    logging.error(e)
    raise e


@mcp.tool("tfo_deploy_all_jobs_of_deploy")
async def tfo_deploy_all_jobs_of_deploy(
        deploy_id: str
):
    """Get list of all jobs for a given TFO deployment"""

    url = f"{settings.consumer_base_url}/admin/deploys/{deploy_id}/jobs"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()
    # Return job_id, status, and created_time for each job. Make sure it is ordered by created_time in descending order
    data = [
        {
            "job_id": job["job_id"],
            "status": job["job_status"],
            "created_time": job["creation_date_time"]
        }
        for job in data
    ]

    # Sort by timestamp (converted from created_time) in descending order
    # Handle date format like 'Fri Aug 8 00:20:22 2025'
    data.sort(key=lambda x: datetime.datetime.strptime(x["created_time"], '%a %b %d %H:%M:%S %Y').timestamp(),
              reverse=True)

    return data

    except Exception as e:
    logging.error(e)
    raise e


@mcp.tool("tfo_job_detail")
async def tfo_job_detail(job_id: str):
    """Get the details of the TFO consumer job using job_id"""

    url = f"{settings.consumer_base_url}/admin/jobs/{job_id}"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()

    return data
    except Exception as e:
    logging.error(e)
    raise e


@mcp.tool("tfo_identify_and_retrieve_jobid_and_deployid")
async def tfo_identify_and_retrieve_jobid_and_deployid(uuid: str):
    """Identify whether the given UUID is a Job ID or Deploy ID and extract complementary IDs.

    Returns:
    - deploy_id: the deploy UUID (input or extracted)
    - target_job: dict containing job_id and status
    - If input is job_id: returns that specific job
    - If input is deploy_id: returns the most recent job
    - deployed_job: dict containing job_id and status (currently deployed job from deploy_details last_run_job_id)

    Raises:
    ValueError: If UUID exists as both job_id and deploy_id (data integrity issue)
    """
    job_url = f"{settings.consumer_base_url}/admin/jobs/{uuid}"
    deploy_url = f"{settings.consumer_base_url}/admin/deploys/{uuid}"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            job_task = client.get(job_url, headers=headers)
    deploy_task = client.get(deploy_url, headers=headers)
    job_res, deploy_res = await asyncio.gather(job_task, deploy_task)

    job_ok = isinstance(job_res, httpx.Response) and 200 <= job_res.status_code < 300
    deploy_ok = isinstance(deploy_res, httpx.Response) and 200 <= deploy_res.status_code < 300

    deploy_id = None
    target_job = {"job_id": None, "status": None}
    deployed_job = {"job_id": None, "status": None}

    if job_ok and not deploy_ok:
        job_data = job_res.json()
    target_job["job_id"] = uuid
    target_job["status"] = job_data.get("job_status")
    deploy_id = job_data.get("deploy_id")

    # Fetch deploy data to get deployed_job_id
    deploy_url2 = f"{settings.consumer_base_url}/admin/deploys/{deploy_id}"
    headers2 = build_auth_headers()
    async with httpx.AsyncClient() as client:
        deploy_res2 = await client.get(deploy_url2, headers=headers2)
    if isinstance(deploy_res2, httpx.Response) and 200 <= deploy_res2.status_code < 300:
        deploy_data2 = deploy_res2.json()
    deploy_details_list = deploy_data2.get("deploy_details", [])
    if deploy_details_list and len(deploy_details_list) > 0:
        deployed_job["job_id"] = deploy_details_list[0].get("last_run_job_id")

    # Fetch deployed job status
    if deployed_job["job_id"]:
        deployed_job_url = f"{settings.consumer_base_url}/admin/jobs/{deployed_job['job_id']}"
    deployed_job_res = await client.get(deployed_job_url, headers=headers2)
    if isinstance(deployed_job_res, httpx.Response) and 200 <= deployed_job_res.status_code < 300:
        deployed_job_data = deployed_job_res.json()
    deployed_job["status"] = deployed_job_data.get("job_status")

    elif deploy_ok and not job_ok:
    deploy_data = deploy_res.json()
    deploy_id = uuid
    deploy_details_list = deploy_data.get("deploy_details", [])
    if deploy_details_list and len(deploy_details_list) > 0:
        deployed_job["job_id"] = deploy_details_list[0].get("last_run_job_id")

    # Get latest job_id from tfo_deploy_all_jobs_of_deploy
    jobs = await tfo_deploy_all_jobs_of_deploy(uuid)
    if jobs and isinstance(jobs, list) and len(jobs) > 0:
        target_job["job_id"] = jobs[0]["job_id"]
    target_job["status"] = jobs[0].get("status")

    # Fetch deployed job status
    if deployed_job["job_id"]:
        deployed_job_url = f"{settings.consumer_base_url}/admin/jobs/{deployed_job['job_id']}"
    headers2 = build_auth_headers()
    async with httpx.AsyncClient() as client:
        deployed_job_res = await client.get(deployed_job_url, headers=headers2)
    if isinstance(deployed_job_res, httpx.Response) and 200 <= deployed_job_res.status_code < 300:
        deployed_job_data = deployed_job_res.json()
    deployed_job["status"] = deployed_job_data.get("job_status")

    elif deploy_ok and job_ok:
    raise ValueError(f"UUID '{uuid}' exists as both job_id and deploy_id - data integrity issue")

    return {
        "deploy_id": deploy_id,
        "target_job": target_job,
        "deployed_job": deployed_job
    }
    except Exception as e:
    logging.error(e)
    raise e


@mcp.tool("tfo_job_templates")
async def tfo_job_templates(job_id: str):
    """Get the templates of the TFO consumer job using job_id"""

    url = f"{settings.consumer_base_url}/admin/jobs/{job_id}?include=tf_templates"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()

    return data
    except Exception as e:
    logging.error(e)
    raise e


@mcp.tool("tfo_get_modules")
async def tfo_get_modules(provider: Optional[str] = None, namespace: Optional[str] = None) -> list:
    """Get the list of modules in TFO.

    Optional filters:
    - provider: filter modules whose 'provider' matches (case-insensitive)
    - namespace: filter modules whose 'namespace' matches (case-insensitive)
    """

    url = f"{settings.consumer_base_url}/admin/module"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()

    # Extract module list
    module_list = data.get("module_list", [])
    if not isinstance(module_list, list):
        module_list = []

    # Apply optional filters client-side
    def _ci(val: Optional[str]) -> str:
        return val.lower() if isinstance(val, str) else ""

    if provider:
        p = provider.lower()
    module_list = [m for m in module_list if isinstance(m, dict) and _ci(m.get("provider")) == p]

    if namespace:
        n = namespace.lower()
    module_list = [m for m in module_list if isinstance(m, dict) and _ci(m.get("namespace")) == n]

    return module_list
    except Exception as e:
    logging.error(e)
    raise e


@mcp.tool("tfo_get_providers")
async def tfo_get_providers() -> list[str]:
    """Return a unique, sorted list of provider names across all modules."""

    url = f"{settings.consumer_base_url}/admin/module"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()

    module_list = data.get("module_list", [])
    if not isinstance(module_list, list):
        module_list = []

    providers = set()
    for m in module_list:
        if isinstance(m, dict):
            p = m.get("provider")
    if isinstance(p, str) and p.strip():
        providers.add(p.strip())

    return sorted(providers)
    except Exception as e:
    logging.error(e)
    raise e


@mcp.tool("tfo_get_namespaces")
async def tfo_get_namespaces() -> list[str]:
    """Return a unique, sorted list of namespaces across all modules."""

    url = f"{settings.consumer_base_url}/admin/module"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()

    module_list = data.get("module_list", [])
    if not isinstance(module_list, list):
        module_list = []

    namespaces = set()
    for m in module_list:
        if isinstance(m, dict):
            ns = m.get("namespace")
    if isinstance(ns, str) and ns.strip():
        namespaces.add(ns.strip())

    return sorted(namespaces)
    except Exception as e:
    logging.error(e)
    raise e


@mcp.tool("tfo_get_module_versions")
async def tfo_get_module_versions(module_ids: list[str]):
    """Return supported versions for only the specified module_ids.

    Assumes backend returns:
    { "module_agg": { "<module_id>": ["<version>", ...] } }
    """
    url = f"{settings.consumer_base_url}/admin/module_agg"
    headers = build_auth_headers()

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers)
    resp.raise_for_status()
    data = resp.json()

    module_ids = module_ids or []
    wanted = set(module_ids)

    agg = data.get("module_agg", {}) if isinstance(data, dict) else {}

    # Filter to requested module_ids; ensure versions is a list of strings
    filtered = {}
    for mid in wanted:
        versions = agg.get(mid)
    if isinstance(versions, list):
        filtered[mid] = [v for v in versions if isinstance(v, str)]

    return filtered
    except Exception as e:
    logging.error(e)
    raise e


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):

    # Mask sensitive headers in request
    req_headers = dict(request.headers)
    if "authorization" in req_headers:
        req_headers["authorization"] = "***masked***"
    if "x-api-key" in req_headers:
        req_headers["x-api-key"] = "***masked***"

    # Try to read the request body
    try:
        body_bytes = await request.body()
    try:
        req_body = json.loads(body_bytes.decode())
    except Exception:
        req_body = body_bytes.decode(errors="replace")
    except Exception:
    req_body = None

    logging.info({
        "event": "incoming_request",
        "method": request.method,
        "path": request.url.path,
        "headers": req_headers,
        "body": req_body
    })

    response = await call_next(request)

    # Mask sensitive headers in response
    resp_headers = dict(response.headers)
    if "authorization" in resp_headers:
        resp_headers["authorization"] = "***masked***"
    if "x-api-key" in resp_headers:
        resp_headers["x-api-key"] = "***masked***"

    # Try to read the response body (handle streaming and large bodies)
    resp_body = None
    if hasattr(response, "body"):
        try:
            if isinstance(response.body, bytes):
            try:
            resp_body = json.loads(response.body.decode())
    except Exception:
    resp_body = response.body.decode(errors="replace")
    else:
    resp_body = str(response.body)
    except Exception:
    resp_body = None
    # For streaming responses, skip body logging

    logging.info({
        "event": "outgoing_response",
        "method": request.method,
        "path": request.url.path,
        "status_code": response.status_code,
        "headers": resp_headers,
        "body": resp_body
    })
    return response


if __name__ == "__main__":
    # Configure logging to have a unified format
    log_level = settings.log_level.upper()

    # Get the root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Remove existing handlers to avoid duplicate logs
    if root_logger.hasHandlers():
        root_logger.handlers.clear()

    # Add a new handler with the desired format
    handler = logging.StreamHandler()
    formatter = JsonFormatter(
        "%(asctime)s %(name)s %(levelname)s %(filename)s %(lineno)d %(message)s"
    )
    handler.setFormatter(formatter)
    root_logger.addHandler(handler)

    # Set SSL environment variables
    os.environ.setdefault("REQUESTS_CA_BUNDLE", settings.ca_bundle_path)
    os.environ.setdefault("SSL_CERT_FILE", settings.ca_bundle_path)

    # Get starlette app from FastMCP
    app = mcp.streamable_http_app()

    # Add request logging middleware
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(CaptureTokenMiddleware)

    # Add health check route
    app.routes.append(Route("/health", health, methods=["GET"]))
    app.routes.append(Route("/health/", health, methods=["GET"]))

    # Start the Uvicorn server
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_config=None,
    )