"""HTTP layer: FastAPI routers, request/response models, and the mapping from domain errors to statuses.

Routers stay thin: validate the body with Pydantic, convert it to a domain value, call a repository
function with the per-request connection (`deps.Connection`), and convert the result back.
"""
