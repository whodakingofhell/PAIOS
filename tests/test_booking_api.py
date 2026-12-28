"""Booking API access: anyone can book, only the key holder can read the lists.

Runs the real handlers in Node with the database client replaced by a fake.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

BACKEND = (Path(__file__).resolve().parents[1]
           / "02 - Projects/Active/AI-Appointment-Assistant/appointment-backend")
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node not installed")

HARNESS = r"""
const Module = require('module');
const path = require('path');
const { endpoint, request } = JSON.parse(process.argv[1]);
let queries = 0;
const rows = [];

function from(table) {
  queries++;
  let result = { data: [], count: 0, error: null };
  const q = {
    insert(row) {
      if (table === 'appointments') {
        rows.push(row);
        result = { data: { id: '12345678-aaaa', ...row }, error: null };
      }
      return q;
    },
    then(resolve) { resolve(result); },
  };
  for (const m of ['select', 'order', 'eq', 'gte', 'lte', 'single']) q[m] = () => q;
  return q;
}

const load = Module._load;
Module._load = function (name, ...rest) {
  if (name === '@supabase/supabase-js') return { createClient: () => ({ from }) };
  return load.call(this, name, ...rest);
};
global.fetch = () => { throw new Error('no network in tests'); };

const res = {
  headers: {},
  setHeader(name, value) { this.headers[name] = value; },
  status(code) { this.code = code; return this; },
  json(body) { this.body = body; return this; },
  end() { return this; },
};
const handler = require(path.join(process.cwd(), 'api', endpoint));
(async () => {
  const calls = request.repeat || 1;
  for (let i = 0; i < calls; i++) await handler({ query: {}, ...request }, res);
  console.log(JSON.stringify({ status: res.code, body: res.body, queries, rows, headers: res.headers }));
})();
"""


def call(endpoint, request, key, extra_env=None):
    env = {k: v for k, v in os.environ.items()
           if k not in ("APP_API_KEY", "DISCORD_WEBHOOK_URL", "ALLOWED_ORIGIN")}
    if key:
        env["APP_API_KEY"] = key
    if extra_env:
        env.update(extra_env)
    run = subprocess.run([NODE, "-e", HARNESS, json.dumps({"endpoint": endpoint, "request": request})],
                         cwd=BACKEND, env=env, capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout.splitlines()[-1])


def booking(**changes):
    body = {"name": "Test Person", "contact": "test@example.com", "phone": "000",
            "service": "PC Support", "date": "2099-01-05", "time": "10:00", "duration": 15}
    return {"method": "POST", "headers": {"x-forwarded-for": "192.0.2.1"}, "body": {**body, **changes}}


@pytest.mark.parametrize("key", [None, "test-key"])
def test_public_page_can_book_whether_or_not_key_is_set(key):
    out = call("book-appointment.js", booking(), key)
    assert out["status"] == 201, out["body"]
    assert [row["name"] for row in out["rows"]] == ["Test Person"]


def test_booking_still_rejects_bad_input():
    out = call("book-appointment.js", booking(time="20:00"), "test-key")
    assert out["status"] == 400
    assert out["rows"] == []


def test_booking_still_limits_repeat_requests():
    out = call("book-appointment.js", {**booking(time="20:00"), "repeat": 6}, "test-key")
    assert out["status"] == 429


@pytest.mark.parametrize("endpoint", ["bookings-list.js", "list-appointments.js"])
@pytest.mark.parametrize("key,sent", [(None, None), (None, "guess"), ("test-key", None), ("test-key", "guess")])
def test_booking_lists_stay_locked(endpoint, key, sent):
    headers = {"x-app-api-key": sent} if sent else {}
    out = call(endpoint, {"method": "GET", "headers": headers}, key)
    assert out["status"] == 401
    assert out["queries"] == 0


@pytest.mark.parametrize("endpoint", ["bookings-list.js", "list-appointments.js"])
def test_booking_lists_open_with_the_key(endpoint):
    out = call(endpoint, {"method": "GET", "headers": {"x-app-api-key": "test-key"}}, "test-key")
    assert out["status"] == 200


@pytest.mark.parametrize("key,sent", [(None, None), (None, "guess"), ("test-key", None), ("test-key", "guess")])
def test_direct_create_stays_locked(key, sent):
    request = booking()
    if sent:
        request["headers"]["x-app-api-key"] = sent
    out = call("bookings-create.js", request, key)
    assert out["status"] == 401
    assert out["queries"] == 0
    assert out["rows"] == []


def test_direct_create_opens_with_the_key():
    request = booking()
    request["headers"]["x-app-api-key"] = "test-key"
    out = call("bookings-create.js", request, "test-key")
    assert out["status"] == 201, out["body"]
    assert len(out["rows"]) == 1


def test_page_does_not_promise_an_email():
    # Nothing in the backend sends email. Change this when something does.
    page = (BACKEND / "public/index.html").read_text(encoding="utf-8")
    assert "confirmation will be sent" not in page
    assert "Please save your reference number" in page


CORS_ENDPOINTS = [
    "bookings-create.js",
    "bookings-list.js",
    "health.js",
    "list-appointments.js",
]
DEFAULT_ORIGIN = "https://appointment-backend-one.vercel.app"


@pytest.mark.parametrize("endpoint", CORS_ENDPOINTS)
def test_cors_echoes_the_default_origin(endpoint):
    out = call(endpoint, {"method": "OPTIONS", "headers": {"origin": DEFAULT_ORIGIN}}, None)
    assert out["status"] == 200
    assert out["headers"]["Access-Control-Allow-Origin"] == DEFAULT_ORIGIN
    assert out["headers"]["Vary"] == "Origin"


@pytest.mark.parametrize("endpoint", CORS_ENDPOINTS)
def test_cors_does_not_allow_unknown_origins(endpoint):
    out = call(endpoint, {"method": "OPTIONS", "headers": {"origin": "https://evil.example"}}, None)
    assert out["status"] == 200
    assert "Access-Control-Allow-Origin" not in out["headers"]
    assert out["headers"]["Vary"] == "Origin"


@pytest.mark.parametrize("endpoint", CORS_ENDPOINTS)
def test_cors_allows_comma_separated_env_origins(endpoint):
    extra = "https://admin.example, https://preview.example"
    out = call(
        endpoint,
        {"method": "OPTIONS", "headers": {"origin": "https://preview.example"}},
        None,
        extra_env={"ALLOWED_ORIGIN": extra},
    )
    assert out["status"] == 200
    assert out["headers"]["Access-Control-Allow-Origin"] == "https://preview.example"
    still_default = call(
        endpoint,
        {"method": "OPTIONS", "headers": {"origin": DEFAULT_ORIGIN}},
        None,
        extra_env={"ALLOWED_ORIGIN": extra},
    )
    assert still_default["headers"]["Access-Control-Allow-Origin"] == DEFAULT_ORIGIN
