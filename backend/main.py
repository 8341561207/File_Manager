"""FastAPI application entry point."""
from fastapi import FastAPI

app = FastAPI(title="Client-Based File Structure Validation API", version="0.1.0")

@app.get("/health", tags=["health"])
def health_check():
    return {"status": "ok"}
