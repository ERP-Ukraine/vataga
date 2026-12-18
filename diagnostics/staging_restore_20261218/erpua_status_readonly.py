"""Only GET the existing documented build-status route for 4233 and 4224.

No rebuild, SQL, DB connection, raw logs, raw errors, response artifacts,
tokens, URLs or configuration values are printed. Unknown response values
remain private; output contains only schema and strict diagnostic signatures.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

BUILD_IDS = (4233, 4224)
SENSITIVE = re.compile(r'token|secret|password|credential|authorization|config|environment|dsn|host|url|uri|database', re.I)
IDENTIFIER = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
ERROR_CLASSES = ('TypeError', 'ValueError', 'NameError', 'KeyError', 'ImportError',
                 'ModuleNotFoundError', 'UndefinedColumn', 'UndefinedTable',
                 'DuplicateColumn', 'DuplicateTable', 'UniqueViolation',
                 'ForeignKeyViolation', 'NotNullViolation', 'ParseError', 'AccessError')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def summarize(data, build_id):
    schema = []
    texts = []

    def walk(value, path='response', depth=0):
        if depth > 6 or len(schema) >= 250:
            return
        if isinstance(value, dict):
            schema.append({'path': path, 'type': 'object'})
            for key, child in list(value.items())[:100]:
                key = str(key)
                safe_key = key if IDENTIFIER.fullmatch(key) else '[nonidentifier_key]'
                if SENSITIVE.search(key):
                    schema.append({'path': path + '.' + safe_key, 'type': 'redacted'})
                else:
                    walk(child, path + '.' + safe_key, depth + 1)
        elif isinstance(value, list):
            schema.append({'path': path, 'type': 'array', 'items': len(value)})
            for index, child in enumerate(value[:10]):
                walk(child, path + '[%s]' % index, depth + 1)
        else:
            item = {'path': path, 'type': type(value).__name__}
            if isinstance(value, str):
                texts.append(value)
                item['characters'] = len(value)
                if path.endswith('.state') and value in ('pending', 'building', 'running', 'failed', 'done', 'cancelled'):
                    item['value'] = value
                elif path.endswith('.display_name') and re.fullmatch(r'Build #' + str(build_id) + r'( \([a-z_]+\))?', value):
                    item['value'] = value
            schema.append(item)

    walk(data)
    text = '\n'.join(texts)
    signatures = []
    patterns = {
        'many2many_relation_conflict': r'Many2many fields ([A-Za-z_][\w.]*) and ([A-Za-z_][\w.]*) use the same table and columns',
        'missing_column': r'column ["\']?([A-Za-z_][\w.]*)["\']? does not exist',
        'missing_relation': r'relation ["\']([A-Za-z_][\w.]*)["\'] does not exist',
        'invalid_model_field': r'Invalid field ["\']([A-Za-z_][\w]*)["\'] on model ["\']([A-Za-z_][\w.]*)["\']',
        'missing_external_id': r'External ID not found in the system: ([A-Za-z_][\w]*\.[A-Za-z_][\w.]*)',
    }
    for kind, pattern in patterns.items():
        for match in re.finditer(pattern, text):
            signatures.append({'kind': kind, 'identifiers': list(match.groups())})
    frames = []
    for match in re.finditer(r'File "[^"\n]*/((?:extra-addons|addons)/[A-Za-z_][\w/]*\.py)", line (\d+), in ([A-Za-z_][\w]*)', text):
        frames.append({'file': match[1], 'line': int(match[2]), 'method': match[3]})
    infrastructure = {}
    if isinstance(data, dict):
        for name in ('status', 'error_code', 'cloudflare_error', 'retryable', 'owner_action_required'):
            if isinstance(data.get(name), (int, bool)):
                infrastructure[name] = data[name]
        for name in ('error_name', 'error_category'):
            if isinstance(data.get(name), str) and re.fullmatch(r'[a-z_]{1,60}', data[name]):
                infrastructure[name] = data[name]
    return {'build': build_id, 'schema': schema, 'infrastructure_error': infrastructure,
            'diagnostic_signatures': signatures[:30],
            'error_classes': [kind for kind in ERROR_CLASSES if re.search(r'\b' + kind + r'\b', text)],
            'trace_frames': frames[-30:]}


def main():
    base = os.environ.get('ERPUSAAS_API_URL', '').rstrip('/')
    token = os.environ.get('ERPUSAAS_DEPLOY_SECRET', '')
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or not token:
        print(json.dumps({'error': 'Missing or incompatible existing API settings; values withheld'}))
        return 1
    opener = urllib.request.build_opener(NoRedirect)
    for build_id in BUILD_IDS:
        request = urllib.request.Request(
            base + '/erpusaas/build/%s/status' % build_id,
            headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}, method='GET')
        try:
            try:
                response = opener.open(request, timeout=30)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                http_status = response.code
                body = response.read(2 * 1024 * 1024 + 1)
            if len(body) > 2 * 1024 * 1024:
                result = {'build': build_id, 'http_status': http_status, 'error': 'Response too large; content withheld'}
            else:
                try:
                    data = json.loads(body)
                except (UnicodeError, ValueError):
                    data = None
                result = (summarize(data, build_id) if data is not None else
                          {'build': build_id, 'error': 'Non-JSON response; content withheld'})
                result['http_status'] = http_status
            print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        except Exception as error:
            print(json.dumps({'build': build_id, 'request_error_class': type(error).__name__, 'details': 'withheld'}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
