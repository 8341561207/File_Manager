"""FastAPI application entry point."""

import asyncio
import sys

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.auth_routes import router as auth_router
from backend.api.client_routes import router as client_router
from backend.api.file_routes import router as file_router
from backend.api.validation_routes import router as validation_router
from backend.api.review_routes import router as review_router
from backend.api.standard_routes import router as standard_router
from backend.api.user_routes import router as user_router

# Psycopg's async driver requires SelectorEventLoop on Windows.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def selector_event_loop() -> asyncio.AbstractEventLoop:
    return asyncio.SelectorEventLoop()


app = FastAPI(
    title="Client-Based File Structure Validation API",
    version="0.1.0",
)

# Allow the local Vite workspace to call the local API during development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:5174", "http://127.0.0.1:5174"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth_router)
app.include_router(client_router)
app.include_router(file_router)
app.include_router(validation_router)
app.include_router(review_router)
app.include_router(standard_router)
app.include_router(user_router)


@app.get("/health", tags=["health"])
def health_check():
    return {"status": "ok"}
