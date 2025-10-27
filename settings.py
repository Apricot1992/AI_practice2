from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
import json
import os

class Settings(BaseSettings):
 """Global application settings loaded from environment variables

 All settings can be overridden using environment variables.
 For example, to override the debug setting, set the environment variable TFO_MCP_DEBUG=true.
 """

 # Application Configuration
 app_name: str = Field(default="TFO MCP Server", description="Application name")
 debug: bool = Field(default=False, description="Enable debug mode")
 host: str = Field(default="0.0.0.0", description="Host to bind to")
 port: int = Field(default=8080, description="Port to bind to")

 # API Configuration
 consumer_base_url: str = Field(
 default="https://localhost:8080",
 description="TFO API base URL"
 )
 api_key: str = Field(
 default="",
 description="API key for authentication"
 )

 # Additional Configuration
 ca_bundle_path: str = Field(
 default="/etc/ssl/certs/ca-certificates.crt",
 description="Path to CA bundle for SSL"
 )
 log_level: str = Field(
 default="info",
 description="Log level for the application"
 )

 oauth_client_id: str = Field(
 default="",
 description="OAuth client ID"
 )

 oauth_client_secret: str = Field(
 default="",
 description="OAuth client secret"
 )
 pingfed_uri: str = Field(
 default="https://pfeddev.wal-mart.com/",
 description="PingFederate base URI for OAuth and OpenID Connect"
 )

 model_config = SettingsConfigDict(
 env_prefix="TFO_MCP_",
 case_sensitive=False,
 # We'll handle the env_file manually since we need to parse JSON
 )

 def __init__(self, **kwargs):
 # Load settings from JSON file before initializing
 env_file_path = "/etc/secrets/env.json"
 if os.path.exists(env_file_path):
 try:
 with open(env_file_path, 'r') as f:
 env_settings = json.load(f)
 # Update kwargs with file settings, which will be overridden by any
 # actual kwargs (env vars) that were passed in
 for key, value in env_settings.items():
 if key not in kwargs: # Don't override env vars with file values
 kwargs[key] = value
 except json.JSONDecodeError:
 print(f"Warning: Could not parse {env_file_path} as JSON")
 except Exception as e:
 print(f"Warning: Error reading {env_file_path}: {e}")

 super().__init__(**kwargs)