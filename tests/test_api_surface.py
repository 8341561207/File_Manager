from backend.main import app


def test_backend_routes_are_registered_and_documented():
    paths = set(app.openapi()["paths"])
    assert {
        "/auth/login",
        "/auth/me",
        "/clients",
        "/clients/mine",
        "/files",
        "/files/{file_id}/versions",
        "/files/{file_id}/download",
        "/standards/current",
        "/standards/{standard_version_id}/download",
        "/validations",
        "/validations/{validation_run_id}",
        "/reviews",
        "/reviews/{review_id}/decision",
        "/reviews/{review_id}/activate",
        "/reviews/audit",
    } <= paths
