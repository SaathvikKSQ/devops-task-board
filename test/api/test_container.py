"""API tests for a running container.

BASE_URL=http://localhost:8080 pytest test/api
"""

import json
import os
import urllib.error
import urllib.request

import pytest

# Fail, rather than skip, when BASE_URL is missing.
BASE_URL = os.environ["BASE_URL"].rstrip("/")


def call(method, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(
        BASE_URL + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    try:
        response = urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, response.read().decode()


def call_json(method, path, payload=None):
    status, body = call(method, path, payload)
    return status, json.loads(body)


def find_task(task_id):
    status, body = call_json("GET", "/api/tasks")
    assert status == 200
    return next((t for t in body["tasks"] if t["id"] == task_id), None)


@pytest.mark.parametrize(
    "path,expected", [("/healthcheck", "healthy"), ("/readyz", "ready")]
)
def test_health_endpoints(path, expected):
    status, body = call_json("GET", path)
    assert status == 200
    assert body["status"] == expected


@pytest.mark.parametrize(
    "path,text",
    [
        ("/", "<title>DevOps Task Board</title>"),
        ("/static/app.js", "loadTasks"),
        ("/static/styles.css", "{"),
        ("/static/images/logo.svg", "<svg"),
        ("/static/images/empty-state.svg", "<svg"),
    ],
)
def test_frontend_is_served(path, text):
    status, body = call("GET", path)
    assert status == 200
    assert text in body


def test_task_lifecycle():
    status, task = call_json("POST", "/api/tasks", {"title": "Container test"})
    assert status == 201
    assert task["done"] is False
    path = f"/api/tasks/{task['id']}"
    assert find_task(task["id"]) == task

    status, updated = call_json("PATCH", path, {"done": True})
    assert status == 200
    assert updated["done"] is True
    assert find_task(task["id"])["done"] is True

    assert call_json("DELETE", path) == (200, {"deleted": task["id"]})
    assert find_task(task["id"]) is None
    assert call("DELETE", path)[0] == 404


@pytest.mark.parametrize("payload", [{}, {"title": "  "}, {"title": "A" * 121}])
def test_invalid_task_is_rejected(payload):
    status, body = call_json("POST", "/api/tasks", payload)
    assert status == 400
    assert "error" in body


def test_missing_task_returns_404():
    assert call("PATCH", "/api/tasks/999999", {"done": True})[0] == 404
    assert call("DELETE", "/api/tasks/999999")[0] == 404


def test_metrics_are_served():
    call("GET", "/api/tasks")
    status, body = call("GET", "/metrics")
    assert status == 200
    assert 'http_requests_total{method="GET",route="/api/tasks",status="200"}' in body
