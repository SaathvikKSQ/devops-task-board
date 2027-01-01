
import json
import logging
import os
import sys
from datetime import datetime, timezone
from functools import wraps
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from database import DatabaseUnavailable, TaskStore, settings_from_env

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
    stream=sys.stdout
)

logger = logging.getLogger('devops-task-board')
logger.setLevel(logging.INFO)

ROOT = Path(__file__).resolve().parent

# Set at startup.
STORE = None


def handle_database_errors(method):
    """Answer with clear JSON instead of dropping the connection."""

    @wraps(method)
    def wrapper(self):
        try:
            return method(self)
        except DatabaseUnavailable as error:
            logger.error('Database unavailable: %s', error)
            return self.respond(
                503,
                {
                    'error': (
                        'The database is unavailable. '
                        'Please try again shortly.'
                    )
                }
            )
        except psycopg.Error:
            logger.exception('Unexpected database error')
            return self.respond(500, {'error': 'Internal server error'})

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

    def log_message(self, fmt, *args):
        logger.info('%s %s', self.address_string(), fmt % args)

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

    @handle_database_errors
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

    @handle_database_errors
    def do_POST(self):
        if urlparse(self.path).path != '/api/tasks':
            return self.respond(404, {'error': 'Not found'})

        obj = self.read_json()
        title = obj.get('title') if obj else None

        if not is_valid_title(title):
            return self.respond(
                400,
                {'error': 'Title must contain 1–120 characters'}
            )

        task = STORE.create(title.strip())

        logger.info('Created task id=%s', task['id'])

        return self.respond(201, task)

    @handle_database_errors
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
            return self.respond(
                400,
                {'error': 'done must be boolean'}
            )

        task = STORE.set_done(task_id, obj['done'])

        if task:
            return self.respond(200, task)

        return self.respond(404, {'error': 'Task not found'})

    @handle_database_errors
    def do_DELETE(self):
        path = urlparse(self.path).path

        if not path.startswith('/api/tasks/'):
            return self.respond(404, {'error': 'Not found'})

        try:
            task_id = int(path.rsplit('/', 1)[-1])
        except ValueError:
            return self.respond(404, {'error': 'Not found'})

        if STORE.delete(task_id):
            return self.respond(200, {'deleted': task_id})

        return self.respond(404, {'error': 'Task not found'})


if __name__ == '__main__':
    try:
        port = int(os.environ.get('PORT', '8080'))
        settings = settings_from_env()
    except ValueError as error:
        logger.critical('Invalid configuration: %s', error)
        sys.exit(1)

    STORE = TaskStore(settings)

    # B104: the app must listen on all interfaces to be reachable from outside
    # its container. Exposure is controlled by Docker and Kubernetes.
    server = ThreadingHTTPServer(
        ('0.0.0.0', port),  # nosec B104
        Handler
    )

    logger.info(
        'DevOps Task Board listening on port %s',
        port
    )

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        STORE.close()

