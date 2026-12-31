"""Model-agnostic local LLM access. Standard library only.

Design rules, in order of importance:

  1. The app must work with no model installed. Every call returns None on any
     failure and the caller falls back to the deterministic path.
  2. No native tool calling. Small local models emit function-call formats
     inconsistently; we ask for strict JSON and dispatch in Python instead.
  3. Deterministic by default (temperature 0) and cached by input hash, so a
     demo gives the same answer twice.

Model is chosen by environment variable, so swapping is a shell command:
    set TWIN_MODEL=nemotron-mini        (Windows)
    export TWIN_MODEL=qwen2.5:7b        (Mac/Linux)
"""
import hashlib
import json
import os
import urllib.error
import urllib.request

MODEL = os.environ.get('TWIN_MODEL', 'qwen2.5:7b')
HOST = os.environ.get('OLLAMA_HOST', 'http://127.0.0.1:11434').rstrip('/')
TIMEOUT = float(os.environ.get('TWIN_LLM_TIMEOUT', '90'))
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'llm_cache.json')

_mem = None


def _load_cache():
    global _mem
    if _mem is None:
        try:
            with open(CACHE, encoding='utf-8') as f:
                _mem = json.load(f)
        except Exception:
            _mem = {}
    return _mem


def _save_cache():
    try:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, 'w', encoding='utf-8') as f:
            json.dump(_mem, f)
    except Exception:
        pass


def _post(path, payload):
    req = urllib.request.Request(
        HOST + path, data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode('utf-8'))


def available():
    """True if a model server is reachable and MODEL is pulled."""
    try:
        req = urllib.request.Request(HOST + '/api/tags')
        with urllib.request.urlopen(req, timeout=5) as r:
            tags = json.loads(r.read().decode('utf-8'))
        names = [m.get('name', '') for m in tags.get('models', [])]
        base = MODEL.split(':')[0]
        return any(n == MODEL or n.split(':')[0] == base for n in names)
    except Exception:
        return False


def status():
    """One line for the UI: which model, and is it reachable."""
    return (f'{MODEL} at {HOST}', available())


def complete(prompt, system=None, as_json=False, schema=None, temperature=0.0):
    """Return the model's reply, or None if anything at all goes wrong."""
    key = hashlib.sha256(
        json.dumps([MODEL, system, prompt, as_json, schema, temperature],
                   sort_keys=True).encode('utf-8')).hexdigest()
    cache = _load_cache()
    if key in cache:
        return cache[key]

    msgs = ([{'role': 'system', 'content': system}] if system else []) + \
           [{'role': 'user', 'content': prompt}]
    payload = {'model': MODEL, 'messages': msgs, 'stream': False,
               'options': {'temperature': temperature}}
    if schema:
        payload['format'] = schema          # newer servers accept a JSON schema
    elif as_json:
        payload['format'] = 'json'

    try:
        out = _post('/api/chat', payload)
    except Exception:
        if schema:                           # older server: retry with plain json mode
            payload['format'] = 'json'
            try:
                out = _post('/api/chat', payload)
            except Exception:
                return None
        else:
            return None

    text = (out.get('message') or {}).get('content')
    if not text:
        return None
    cache[key] = text
    _save_cache()
    return text


def complete_json(prompt, system=None, schema=None, required=()):
    """Strict JSON out, validated. None if the model is absent or the reply is unusable."""
    text = complete(prompt, system=system, as_json=True, schema=schema)
    if not text:
        return None
    try:
        data = json.loads(text)
    except Exception:
        s, e = text.find('{'), text.rfind('}')     # tolerate prose around the object
        if s < 0 or e <= s:
            return None
        try:
            data = json.loads(text[s:e + 1])
        except Exception:
            return None
    if not isinstance(data, dict):
        return None
    if any(k not in data for k in required):
        return None
    return data
