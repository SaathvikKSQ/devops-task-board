// Each virtual user repeats: list, create, complete, delete. No pauses, so the test
// shows the highest speed for this number of users. Started by test/load/run.py.
import http from 'k6/http';
import { check } from 'k6';

const url = `${__ENV.BASE_URL}/api/tasks`;
const json = { 'Content-Type': 'application/json' };
const prefix = 'k6-load-';

export const options = {
  vus: Number(__ENV.VUS),
  duration: __ENV.DURATION,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'max'],
  thresholds: {
    http_req_failed: ['rate<0.001'],
    http_req_duration: ['p(95)<500'],
    // One line per operation makes k6 report each of them separately.
    'http_req_duration{name:list}': ['p(95)<500'],
    'http_req_duration{name:create}': ['p(95)<500'],
    'http_req_duration{name:complete}': ['p(95)<500'],
    'http_req_duration{name:delete}': ['p(95)<500'],
  },
};

function params(name) {
  return { headers: json, tags: { name }, timeout: '10s' };
}

export default function () {
  const list = http.get(url, params('list'));
  check(list, { 'list: 200': (r) => r.status === 200 });

  const title = JSON.stringify({ title: `${prefix}${__VU}-${__ITER}` });
  const created = http.post(url, title, params('create'));
  if (!check(created, { 'create: 201': (r) => r.status === 201 })) return;

  const task = `${url}/${created.json('id')}`;
  const done = http.patch(task, '{"done": true}', params('complete'));
  check(done, { 'complete: 200': (r) => r.status === 200 });
  const gone = http.del(task, null, params('delete'));
  check(gone, { 'delete: 200': (r) => r.status === 200 });
}

// Remove tasks left behind by a failed or interrupted round.
export function teardown() {
  for (const task of http.get(url).json('tasks')) {
    if (task.title.startsWith(prefix)) http.del(`${url}/${task.id}`);
  }
}
