
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import psycopg
import pytest

# --------------------------------------------------
# Locate and import application
# --------------------------------------------------

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..",
        "devops-task-board"
    )
)

import app  # noqa: E402 - needs the path set above
from database import SCHEMA, TaskStore, settings_from_env  # noqa: E402
from observability import JsonFormatter  # noqa: E402
from prometheus_client import REGISTRY  # noqa: E402

Handler = app.Handler


# --------------------------------------------------
# Test Server Fixture
# --------------------------------------------------

@pytest.fixture(scope="module")
def test_server():
    """
    Start the application's HTTP server on a
    randomly allocated local port.
    """

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        Handler
    )

    port = server.server_address[1]

    thread = threading.Thread(
        target=server.serve_forever,
        daemon=True
    )

    thread.start()

    yield f"http://127.0.0.1:{port}"

    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


# --------------------------------------------------
# Reset task data before each test
# --------------------------------------------------

@pytest.fixture(scope="session")
def database():
    """
    A connection to the test database. Start one with
    scripts/start-test-db.sh. Tests fail without it.
    """

    with psycopg.connect(
        **settings_from_env(), autocommit=True
    ) as conn:
        yield conn


@pytest.fixture(scope="session")
def store(database):
    task_store = TaskStore(settings_from_env())
    yield task_store
    task_store.close()


@pytest.fixture(autouse=True)
def reset_tasks(database, store, monkeypatch):
    """
    Ensure tests are independent by recreating the
    table with its original three tasks.
    """

    database.execute("DROP TABLE IF EXISTS tasks")
    database.execute(SCHEMA.read_bytes())
    monkeypatch.setattr(app, "STORE", store)


# --------------------------------------------------
# Helper for HTTP requests
# --------------------------------------------------

def wait_for_server():
    """
    The app counts and logs a request just after it
    sends the answer. Wait for that, so tests do not
    read metrics or logs too early.
    """

    for thread in threading.enumerate():
        if "process_request_thread" in thread.name:
            thread.join(timeout=5)
            assert not thread.is_alive()


def make_request(
    base_url,
    path,
    method="GET",
    payload=None
):
    """
    Send HTTP requests and return:
    (status_code, response_body, headers)
    """

    headers = {}

    data = None

    if payload is not None:
        data = json.dumps(payload).encode("utf-8")

        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(
        f"{base_url}{path}",
        data=data,
        headers=headers,
        method=method
    )

    try:
        response = urllib.request.urlopen(
            request,
            timeout=5
        )

    except urllib.error.HTTPError as error:
        response = error

    with response:
        body = response.read().decode("utf-8")

    wait_for_server()

    return (
        response.status,
        body,
        response.headers
    )


# ==================================================
# HEALTH CHECK TESTS
# ==================================================

def test_healthcheck_status_200(test_server):

    status, body, headers = make_request(
        test_server,
        "/healthcheck"
    )

    assert status == 200


def test_healthcheck_response_body(test_server):

    status, body, headers = make_request(
        test_server,
        "/healthcheck"
    )

    data = json.loads(body)

    assert data["status"] == "healthy"


def test_healthcheck_content_type(test_server):

    status, body, headers = make_request(
        test_server,
        "/healthcheck"
    )

    assert "application/json" in headers.get(
        "Content-Type", ""
    )


def test_healthcheck_has_timestamp(test_server):

    status, body, headers = make_request(
        test_server,
        "/healthcheck"
    )

    data = json.loads(body)

    assert "timestamp" in data
    assert isinstance(data["timestamp"], str)


# ==================================================
# READINESS TESTS
# ==================================================

def test_readyz_status_200(test_server):

    status, body, headers = make_request(
        test_server,
        "/readyz"
    )

    assert status == 200


def test_readyz_response_body(test_server):

    status, body, headers = make_request(
        test_server,
        "/readyz"
    )

    data = json.loads(body)

    assert data["status"] == "ready"


# ==================================================
# TASK LISTING TESTS
# ==================================================

def test_get_tasks_status_200(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks"
    )

    assert status == 200


def test_get_tasks_returns_json(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks"
    )

    data = json.loads(body)

    assert "tasks" in data
    assert isinstance(data["tasks"], list)


def test_get_tasks_initial_count(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks"
    )

    data = json.loads(body)

    assert len(data["tasks"]) == 3


# ==================================================
# TASK CREATION TESTS
# ==================================================

def test_create_task_success(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={
            "title": "Deploy application to EKS"
        }
    )

    data = json.loads(body)

    assert status == 201

    assert data["title"] == (
        "Deploy application to EKS"
    )

    assert data["done"] is False

    assert data["id"] == 4


def test_create_task_increases_count(test_server):

    make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={
            "title": "Configure Grafana"
        }
    )

    status, body, headers = make_request(
        test_server,
        "/api/tasks"
    )

    data = json.loads(body)

    assert len(data["tasks"]) == 4


def test_create_task_empty_title(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={
            "title": ""
        }
    )

    assert status == 400


def test_create_task_whitespace_title(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={
            "title": "   "
        }
    )

    assert status == 400


def test_create_task_missing_title(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={}
    )

    assert status == 400


def test_create_task_title_too_long(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={
            "title": "A" * 121
        }
    )

    assert status == 400


def test_create_task_trims_whitespace(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={
            "title": "  Configure ArgoCD  "
        }
    )

    data = json.loads(body)

    assert status == 201

    assert data["title"] == "Configure ArgoCD"


# ==================================================
# TASK UPDATE TESTS
# ==================================================

def test_mark_task_completed(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks/2",
        method="PATCH",
        payload={
            "done": True
        }
    )

    data = json.loads(body)

    assert status == 200

    assert data["id"] == 2

    assert data["done"] is True


def test_mark_task_incomplete(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks/1",
        method="PATCH",
        payload={
            "done": False
        }
    )

    data = json.loads(body)

    assert status == 200

    assert data["done"] is False


def test_update_nonexistent_task(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks/999",
        method="PATCH",
        payload={
            "done": True
        }
    )

    assert status == 404


def test_update_invalid_done_value(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks/1",
        method="PATCH",
        payload={
            "done": "yes"
        }
    )

    assert status == 400


# ==================================================
# TASK DELETION TESTS
# ==================================================

def test_delete_task_success(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks/2",
        method="DELETE"
    )

    data = json.loads(body)

    assert status == 200

    assert data["deleted"] == 2


def test_delete_task_reduces_count(test_server):

    make_request(
        test_server,
        "/api/tasks/2",
        method="DELETE"
    )

    status, body, headers = make_request(
        test_server,
        "/api/tasks"
    )

    data = json.loads(body)

    assert len(data["tasks"]) == 2


def test_delete_nonexistent_task(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks/999",
        method="DELETE"
    )

    assert status == 404


# ==================================================
# FRONTEND TESTS
# ==================================================

def test_homepage_status_200(test_server):

    status, body, headers = make_request(
        test_server,
        "/"
    )

    assert status == 200


def test_homepage_contains_title(test_server):

    status, body, headers = make_request(
        test_server,
        "/"
    )

    assert "DevOps Task Board" in body


def test_homepage_content_type(test_server):

    status, body, headers = make_request(
        test_server,
        "/"
    )

    assert "text/html" in headers.get(
        "Content-Type", ""
    )


# ==================================================
# STATIC FILE TESTS
# ==================================================

@pytest.mark.parametrize(
    "path,content_type",
    [
        ("/static/styles.css", "text/css"),
        (
            "/static/app.js",
            "application/javascript"
        ),
        (
            "/static/images/logo.svg",
            "image/svg+xml"
        ),
        (
            "/static/images/empty-state.svg",
            "image/svg+xml"
        )
    ]
)
def test_static_files(
    test_server,
    path,
    content_type
):

    status, body, headers = make_request(
        test_server,
        path
    )

    assert status == 200

    assert content_type in headers.get(
        "Content-Type", ""
    )

    assert len(body) > 0


# ==================================================
# ERROR HANDLING TESTS
# ==================================================

def test_unknown_route_returns_404(test_server):

    status, body, headers = make_request(
        test_server,
        "/unknown"
    )

    assert status == 404


def test_unknown_api_route_returns_404(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/unknown"
    )

    assert status == 404


def test_invalid_task_id_returns_404(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks/invalid",
        method="DELETE"
    )

    assert status == 404


# ==================================================
# RESPONSE HEADER TESTS
# ==================================================

def test_security_header_present(test_server):

    status, body, headers = make_request(
        test_server,
        "/healthcheck"
    )

    assert headers.get(
        "X-Content-Type-Options"
    ) == "nosniff"


# ==================================================
# LOGGING TESTS
# ==================================================

def test_logger_exists():

    assert app.logger is not None

    assert app.logger.name == "devops-task-board"


def test_logging_configuration():

    assert app.logger.isEnabledFor(
        app.logging.INFO
    )



# ==================================================
# ADDITIONAL BEHAVIOUR TESTS
# ==================================================

def send_raw(base_url, path, method, data):
    """Send a body exactly as given, even if it is not valid JSON."""

    request = urllib.request.Request(
        f"{base_url}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method=method
    )

    try:
        response = urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as error:
        response = error

    with response:
        return response.status, json.loads(response.read())


def list_tasks(base_url):
    return json.loads(make_request(base_url, "/api/tasks")[1])["tasks"]


def test_listed_tasks_have_expected_fields(test_server):

    for task in list_tasks(test_server):
        assert set(task) == {"id", "title", "done"}
        assert isinstance(task["id"], int)
        assert isinstance(task["title"], str)
        assert isinstance(task["done"], bool)


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"\xff\xfe",
        b"[]",
        b'"text"',
        b'{"title": 123}',
        b'{"title": null}',
        b""
    ]
)
def test_create_rejects_bad_body(test_server, body):

    status, data = send_raw(
        test_server, "/api/tasks", "POST", body
    )

    assert status == 400
    assert "error" in data
    assert len(list_tasks(test_server)) == 3


def test_create_rejects_body_over_4096_bytes(test_server):

    # The title itself is valid, so only the size can cause the rejection.
    body = json.dumps(
        {"title": "ok", "padding": "x" * 4096}
    ).encode()

    status, data = send_raw(
        test_server, "/api/tasks", "POST", body
    )

    assert status == 400


def test_create_accepts_120_character_title(test_server):

    status, body, headers = make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={"title": "A" * 120}
    )

    assert status == 201


def test_completed_task_is_saved(test_server):

    make_request(
        test_server,
        "/api/tasks/2",
        method="PATCH",
        payload={"done": True}
    )

    tasks = {t["id"]: t for t in list_tasks(test_server)}

    assert tasks[2]["done"] is True


@pytest.mark.parametrize(
    "body", [b"not json", b"{}", b'{"done": 1}', b'{"done": null}']
)
def test_update_rejects_bad_body(test_server, body):

    status, data = send_raw(
        test_server, "/api/tasks/2", "PATCH", body
    )

    assert status == 400
    assert "error" in data


def test_deleted_task_is_gone(test_server):

    make_request(test_server, "/api/tasks/2", method="DELETE")

    assert 2 not in [t["id"] for t in list_tasks(test_server)]

    status, body, headers = make_request(
        test_server, "/api/tasks/2", method="DELETE"
    )

    assert status == 404


@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("PATCH", "/api/tasks/999", {"done": True}),
        ("DELETE", "/api/tasks/999", None)
    ]
)
def test_missing_task_has_error_message(
    test_server, method, path, payload
):

    status, body, headers = make_request(
        test_server, path, method=method, payload=payload
    )

    assert status == 404
    assert json.loads(body) == {"error": "Task not found"}


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/unknown"),
        ("PATCH", "/api/unknown"),
        ("PATCH", "/api/tasks/invalid"),
        ("DELETE", "/api/unknown")
    ]
)
def test_unknown_routes_for_writes(test_server, method, path):

    status, body, headers = make_request(
        test_server, path, method=method, payload={"done": True}
    )

    assert status == 404


@pytest.mark.parametrize(
    "title", ["a\x00b", "\x00", "broken \ud800 unicode"]
)
def test_create_rejects_text_the_database_cannot_store(
    test_server, title
):

    status, body, headers = make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={"title": title}
    )

    assert status == 400


def test_title_is_stored_exactly(test_server):

    title = "Robert'); DROP TABLE tasks;-- \u2713 %s"

    make_request(
        test_server,
        "/api/tasks",
        method="POST",
        payload={"title": title}
    )

    assert list_tasks(test_server)[-1]["title"] == title


@pytest.mark.parametrize("task_id", ["0", "-1", "9" * 30])
@pytest.mark.parametrize(
    "method,payload", [("PATCH", {"done": True}), ("DELETE", None)]
)
def test_out_of_range_id_returns_404(
    test_server, method, payload, task_id
):

    status, body, headers = make_request(
        test_server,
        f"/api/tasks/{task_id}",
        method=method,
        payload=payload
    )

    assert status == 404


# ==================================================
# DATABASE TESTS
# ==================================================

def test_two_replicas_share_tasks(store):

    other = TaskStore(settings_from_env())

    try:
        created = store.create("Shared task")
        assert created in other.list()

        other.set_done(created["id"], True)
        assert created["id"] in [
            t["id"] for t in store.list() if t["done"]
        ]
    finally:
        other.close()


def test_replicas_starting_together_create_schema_once(database):

    database.execute("DROP TABLE tasks")
    stores = [TaskStore(settings_from_env()) for _ in range(4)]
    errors = []

    def start(task_store):
        try:
            task_store.check()
        except Exception as error:
            errors.append(error)

    threads = [
        threading.Thread(target=start, args=(s,)) for s in stores
    ]

    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert errors == []
        assert len(stores[0].list()) == 3
    finally:
        for task_store in stores:
            task_store.close()


def test_deleted_tasks_do_not_return_after_restart(store):

    for task in store.list():
        store.delete(task["id"])

    restarted = TaskStore(settings_from_env())

    try:
        assert restarted.list() == []
    finally:
        restarted.close()


def test_recovers_after_connections_are_dropped(
    test_server, database
):

    assert list_tasks(test_server)

    database.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
        " WHERE datname = current_database()"
        " AND pid <> pg_backend_pid()"
    )

    assert len(list_tasks(test_server)) == 3


@pytest.fixture
def database_down(monkeypatch):
    """Point the application at a port where nothing listens."""

    down = TaskStore(
        {**settings_from_env(), "host": "127.0.0.1", "port": "1"}
    )
    monkeypatch.setattr(app, "STORE", down)
    yield
    down.close()


def test_health_when_database_is_down(test_server, database_down):

    assert make_request(test_server, "/readyz")[0] == 503
    assert make_request(test_server, "/healthcheck")[0] == 200
    assert make_request(test_server, "/")[0] == 200


@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("GET", "/api/tasks", None),
        ("POST", "/api/tasks", {"title": "x"}),
        ("PATCH", "/api/tasks/1", {"done": True}),
        ("DELETE", "/api/tasks/1", None)
    ]
)
def test_api_when_database_is_down(
    test_server, database_down, method, path, payload
):

    status, body, headers = make_request(
        test_server, path, method=method, payload=payload
    )

    assert status == 503
    assert "database is unavailable" in json.loads(body)["error"]


def test_unexpected_database_error_hides_details(
    test_server, database
):

    database.execute("DROP TABLE tasks")

    status, body, headers = make_request(test_server, "/api/tasks")

    assert status == 500
    assert json.loads(body) == {"error": "Internal server error"}


def test_missing_settings_are_named(monkeypatch):

    monkeypatch.delenv("DB_PASSWORD")

    with pytest.raises(ValueError, match="DB_PASSWORD"):
        settings_from_env()


# ==================================================
# METRICS AND LOGGING TESTS
# ==================================================

@pytest.fixture
def increase():
    """Return how much a metric grew since the test started."""

    def key(name, labels):
        return name, tuple(sorted(labels.items()))

    before = {
        key(sample.name, sample.labels): sample.value
        for metric in REGISTRY.collect()
        for sample in metric.samples
    }

    def _increase(name, **labels):
        now = REGISTRY.get_sample_value(name, labels) or 0
        return now - before.get(key(name, labels), 0)

    return _increase


@pytest.fixture
def json_logs(caplog):
    """Return the log lines exactly as the application prints them."""

    caplog.set_level("INFO")

    def _logs(event):
        lines = [
            json.loads(JsonFormatter().format(record))
            for record in caplog.records
        ]
        return [line for line in lines if line["event"] == event]

    return _logs


def test_metrics_endpoint_lists_all_metrics(test_server):

    status, body, headers = make_request(test_server, "/metrics")

    assert status == 200
    assert headers["Content-Type"].startswith("text/plain")

    for name in (
        "http_requests_total",
        "http_request_duration_seconds",
        "task_operations_total",
        "task_operation_failures_total",
        "database_connection_errors_total"
    ):
        assert f"# TYPE {name} " in body


def test_requests_are_counted_by_route_not_by_id(
    test_server, increase
):

    for task_id in (1, 2, 999):
        make_request(
            test_server,
            f"/api/tasks/{task_id}?x=1",
            method="DELETE"
        )

    labels = {"method": "DELETE", "route": "/api/tasks/{id}"}

    assert increase("http_requests_total", status="200", **labels) == 2
    assert increase("http_requests_total", status="404", **labels) == 1
    assert increase(
        "http_request_duration_seconds_count", **labels
    ) == 3


def test_unknown_paths_share_one_route(test_server, increase):

    for path in ("/a", "/b", "/wp-login.php"):
        make_request(test_server, path)

    assert increase(
        "http_requests_total",
        method="GET", route="other", status="404"
    ) == 3


def test_task_operations_are_counted(test_server, increase):

    make_request(
        test_server, "/api/tasks",
        method="POST", payload={"title": "x"}
    )
    for done in (True, False):
        make_request(
            test_server, "/api/tasks/2",
            method="PATCH", payload={"done": done}
        )
    make_request(test_server, "/api/tasks/2", method="DELETE")

    for operation in ("create", "complete", "reopen", "delete"):
        assert increase(
            "task_operations_total", operation=operation
        ) == 1


@pytest.mark.parametrize(
    "method,path,payload,operation,reason",
    [
        ("POST", "/api/tasks", {}, "create", "invalid"),
        ("PATCH", "/api/tasks/1", {}, "update", "invalid"),
        (
            "PATCH", "/api/tasks/999",
            {"done": True}, "update", "not_found"
        ),
        ("DELETE", "/api/tasks/999", None, "delete", "not_found")
    ]
)
def test_failed_operations_are_counted(
    test_server, increase, method, path, payload, operation, reason
):

    make_request(test_server, path, method=method, payload=payload)

    assert increase(
        "task_operation_failures_total",
        operation=operation, reason=reason
    ) == 1


def test_database_outage_is_counted_and_logged(
    test_server, database_down, increase, json_logs
):

    make_request(test_server, "/readyz")
    make_request(
        test_server, "/api/tasks",
        method="POST", payload={"title": "x"}
    )

    assert increase("database_connection_errors_total") == 2
    assert increase(
        "task_operation_failures_total",
        operation="create", reason="database"
    ) == 1
    assert increase(
        "http_requests_total",
        method="POST", route="/api/tasks", status="503"
    ) == 1

    assert json_logs("database_unavailable")[0]["level"] == "ERROR"
    assert [
        (line["route"], line["status"])
        for line in json_logs("http_request")
    ] == [("/readyz", 503), ("/api/tasks", 503)]


def test_request_log_has_all_fields(test_server, json_logs):

    make_request(
        test_server, "/api/tasks",
        method="POST", payload={"title": "x"}
    )

    line = json_logs("http_request")[0]

    assert line["timestamp"].endswith("+00:00")
    assert line["level"] == "INFO"
    assert line["method"] == "POST"
    assert line["route"] == "/api/tasks"
    assert line["status"] == 201
    assert line["duration_ms"] >= 0
    assert json_logs("task_create")[0]["task_id"] == 4


def test_successful_probes_are_not_logged(test_server, json_logs):

    for path in ("/healthcheck", "/readyz", "/metrics"):
        assert make_request(test_server, path)[0] == 200

    assert json_logs("http_request") == []


def test_exceptions_stay_on_one_json_line():

    try:
        raise RuntimeError("line one\nline two")
    except RuntimeError:
        record = app.logger.makeRecord(
            "x", 40, "f", 1, "failed", (), sys.exc_info()
        )

    text = JsonFormatter().format(record)

    assert "\n" not in text
    assert "RuntimeError" in json.loads(text)["exception"]
