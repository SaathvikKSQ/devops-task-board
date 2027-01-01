
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from functools import wraps
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from database import DatabaseUnavailable, TaskStore, settings_from_env
from observability import (
    DATABASE_ERRORS,
    HTTP_DURATION,
    HTTP_REQUESTS,
    TASK_FAILURES,
    TASK_OPERATIONS,
    configure_logging,
)
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

configure_logging()

logger = logging.getLogger('devops-task-board')
logger.setLevel(logging.INFO)

ROOT = Path(__file__).resolve().parent

# Set at startup.
STORE = None


# Called every few seconds by Kubernetes and Prometheus. Logged only on failure.
QUIET_ROUTES = ('/healthcheck', '/readyz', '/metrics')

WRITE_OPERATIONS = {
    'POST': 'create',
    'PATCH': 'update',
    'DELETE': 'delete'
}


def log(level, event, message, **fields):
    logger.log(
        level,
        message,
        extra={'fields': {'event': event, **fields}}
    )


def route_of(path):
    """Group paths, so metrics do not get a new series for every task id."""

    if path in ('/', '/api/tasks', *QUIET_ROUTES):
        return path
    if path.startswith('/api/tasks/'):
        return '/api/tasks/{id}'
    if path.startswith('/static/'):
        return '/static/*'
    return 'other'


def observed(method):
    """Turn database errors into clear answers, then log and count the request."""

    @wraps(method)
    def wrapper(self):
        start = time.perf_counter()
        route = route_of(urlparse(self.path).path)
        operation = WRITE_OPERATIONS.get(self.command)
        self.status = 500

        try:
            method(self)
        except DatabaseUnavailable as error:
            DATABASE_ERRORS.inc()
            log(
                logging.ERROR,
                'database_unavailable',
                str(error),
                route=route
            )
            if operation:
                TASK_FAILURES.labels(operation, 'database').inc()
            self.respond(
                503,
                {
                    'error': (
                        'The database is unavailable. '
                        'Please try again shortly.'
                    )
                }
            )
        except psycopg.Error:
            logger.exception(
                'Unexpected database error',
                extra={'fields': {'event': 'database_error', 'route': route}}
            )
            if operation:
                TASK_FAILURES.labels(operation, 'database').inc()
            self.respond(500, {'error': 'Internal server error'})
        finally:
            seconds = time.perf_counter() - start
            HTTP_REQUESTS.labels(self.command, route, self.status).inc()
            HTTP_DURATION.labels(self.command, route).observe(seconds)

            if route not in QUIET_ROUTES or self.status >= 400:
                log(
                    logging.ERROR if self.status >= 500 else logging.INFO,
                    'http_request',
                    f'{self.command} {route} {self.status}',
                    method=self.command,
                    route=route,
                    status=self.status,
                    duration_ms=round(seconds * 1000, 1),
                    client=self.client_address[0]
                )

    return wrapper


def is_valid_title(title):
    if not isinstance(title, str) or not 0 < len(title.strip()) <= 120:
        return False

    # PostgreSQL cannot store NUL characters or broken Unicode.
    try:
        title.encode('utf-8')
    except UnicodeEncodeError:
        return False

    return '\x00' not in title


class Handler(BaseHTTPRequestHandler):

    def log_request(self, code='-', size='-'):
        """Requests are logged by observed()."""

    def log_message(self, fmt, *args):
        log(logging.WARNING, 'http_error', fmt % args)

    def send_response(self, code, message=None):
        self.status = int(code)
        super().send_response(code, message)

    def send_bytes(
        self,
        code,
        body,
        content_type='application/json; charset=utf-8'
    ):
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def respond(self, code, obj):
        self.send_bytes(code, json.dumps(obj).encode('utf-8'))

    def read_json(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))

            if not 0 < size <= 4096:
                return None

            obj = json.loads(self.rfile.read(size))

            return obj if isinstance(obj, dict) else None

        except (ValueError, json.JSONDecodeError):
            return None

    @observed
    def do_GET(self):
        path = urlparse(self.path).path

        # Only readiness depends on the database. If liveness did too,
        # Kubernetes would restart healthy Pods during a database outage.
        if path == '/readyz':
            STORE.check()

        if path in ('/healthcheck', '/readyz'):
            return self.respond(
                200,
                {
                    'status': (
                        'healthy'
                        if path == '/healthcheck'
                        else 'ready'
                    ),
                    'timestamp': datetime.now(
                        timezone.utc
                    ).isoformat()
                }
            )

        if path == '/metrics':
            return self.send_bytes(
                200,
                generate_latest(),
                CONTENT_TYPE_LATEST
            )

        if path == '/api/tasks':
            return self.respond(200, {'tasks': STORE.list()})

        files = {
            '/': (
                'index.html',
                'text/html; charset=utf-8'
            ),
            '/static/styles.css': (
                'static/styles.css',
                'text/css; charset=utf-8'
            ),
            '/static/app.js': (
                'static/app.js',
                'application/javascript; charset=utf-8'
            ),
            '/static/images/logo.svg': (
                'static/images/logo.svg',
                'image/svg+xml'
            ),
            '/static/images/empty-state.svg': (
                'static/images/empty-state.svg',
                'image/svg+xml'
            )
        }

        if path not in files:
            return self.respond(404, {'error': 'Not found'})

        filename, content_type = files[path]

        return self.send_bytes(
            200,
            (ROOT / filename).read_bytes(),
            content_type
        )

    @observed
    def do_POST(self):
        if urlparse(self.path).path != '/api/tasks':
            return self.respond(404, {'error': 'Not found'})

        obj = self.read_json()
        title = obj.get('title') if obj else None

        if not is_valid_title(title):
            TASK_FAILURES.labels('create', 'invalid').inc()
            return self.respond(
                400,
                {'error': 'Title must contain 1–120 characters'}
            )

        task = STORE.create(title.strip())

        TASK_OPERATIONS.labels('create').inc()
        log(logging.INFO, 'task_create', 'Task created', task_id=task['id'])

        return self.respond(201, task)

    @observed
    def do_PATCH(self):
        path = urlparse(self.path).path

        if not path.startswith('/api/tasks/'):
            return self.respond(404, {'error': 'Not found'})

        try:
            task_id = int(path.rsplit('/', 1)[-1])
        except ValueError:
            return self.respond(404, {'error': 'Not found'})

        obj = self.read_json()

        if not obj or not isinstance(obj.get('done'), bool):
            TASK_FAILURES.labels('update', 'invalid').inc()
            return self.respond(
                400,
                {'error': 'done must be boolean'}
            )

        task = STORE.set_done(task_id, obj['done'])

        if task:
            operation = 'complete' if task['done'] else 'reopen'
            TASK_OPERATIONS.labels(operation).inc()
            log(
                logging.INFO,
                f'task_{operation}',
                'Task updated',
                task_id=task_id
            )
            return self.respond(200, task)

        TASK_FAILURES.labels('update', 'not_found').inc()
        return self.respond(404, {'error': 'Task not found'})

    @observed
    def do_DELETE(self):
        path = urlparse(self.path).path

        if not path.startswith('/api/tasks/'):
            return self.respond(404, {'error': 'Not found'})

        try:
            task_id = int(path.rsplit('/', 1)[-1])
        except ValueError:
            return self.respond(404, {'error': 'Not found'})

        if STORE.delete(task_id):
            TASK_OPERATIONS.labels('delete').inc()
            log(
                logging.INFO,
                'task_delete',
                'Task deleted',
                task_id=task_id
            )
            return self.respond(200, {'deleted': task_id})

        TASK_FAILURES.labels('delete', 'not_found').inc()
        return self.respond(404, {'error': 'Task not found'})


class Server(ThreadingHTTPServer):

    def handle_error(self, request, client_address):
        """Log crashes as JSON too, instead of a plain-text traceback."""

        if isinstance(sys.exception(), ConnectionError):
            log(logging.WARNING, 'client_disconnected', 'Client disconnected')
        else:
            logger.exception(
                'Unhandled error',
                extra={'fields': {'event': 'unhandled_error'}}
            )


if __name__ == '__main__':
    try:
        port = int(os.environ.get('PORT', '8080'))
        settings = settings_from_env()
    except ValueError as error:
        log(
            logging.CRITICAL,
            'invalid_configuration',
            f'Invalid configuration: {error}'
        )
        sys.exit(1)

    STORE = TaskStore(settings)

    # B104: the app must listen on all interfaces to be reachable from outside
    # its container. Exposure is controlled by Docker and Kubernetes.
    server = Server(
        ('0.0.0.0', port),  # nosec B104
        Handler
    )

    log(logging.INFO, 'startup', 'DevOps Task Board started', port=port)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        STORE.close()
        log(logging.INFO, 'shutdown', 'DevOps Task Board stopped')

