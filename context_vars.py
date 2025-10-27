import contextvars

# Shared context variables for request and auth token
auth_token_context_var = contextvars.ContextVar("auth_token_context_var")