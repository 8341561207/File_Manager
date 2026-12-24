
"""FastAPI application entry point."""

import asyncio
import sys

from fastapi import FastAPI

from backend.api.auth_routes import router as auth_router
from backend.api.client_routes import router as client_router
from backend.api.file_routes import router as file_router
from backend.api.validation_routes import router as validation_router
from backend.api.review_routes import router as review_router
from backend.api.standard_routes import router as standard_router

# Psycopg's async driver requires SelectorEventLoop on Windows.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

app = FastAPI(
    title="Client-Based File Structure Validation API",
    version="0.1.0",
)

app.include_router(auth_router)
app.include_router(client_router)
app.include_router(file_router)
app.include_router(validation_router)
app.include_router(review_router)
app.include_router(standard_router)


@app.get("/health", tags=["health"])
def health_check():
    return {"status": "ok"}
