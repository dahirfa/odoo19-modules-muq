"""Minimal Firebase Cloud Messaging (HTTP v1) sender.

No ORM access in here: the functions are called after the database
transaction is committed (see ``mgs.app.notification._queue_push``), so a
slow or failing push never blocks or rolls back business data.
"""
import base64
import json
import logging
import threading
import time

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

_logger = logging.getLogger(__name__)

TOKEN_URL = 'https://oauth2.googleapis.com/token'
SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'
SEND_URL = 'https://fcm.googleapis.com/v1/projects/%s/messages:send'
TIMEOUT = 10

_token_cache = {}
_lock = threading.Lock()


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=')


def _access_token(service_account):
    """Return a cached OAuth2 access token for the service account."""
    key = service_account['client_email']
    with _lock:
        cached = _token_cache.get(key)
        if cached and cached[1] > time.time() + 60:
            return cached[0]
    now = int(time.time())
    header = {'alg': 'RS256', 'typ': 'JWT'}
    claims = {
        'iss': service_account['client_email'],
        'scope': SCOPE,
        'aud': TOKEN_URL,
        'iat': now,
        'exp': now + 3600,
    }
    signing_input = b'.'.join([
        _b64(json.dumps(header, separators=(',', ':')).encode()),
        _b64(json.dumps(claims, separators=(',', ':')).encode()),
    ])
    private_key = serialization.load_pem_private_key(
        service_account['private_key'].encode(), password=None)
    signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    assertion = b'.'.join([signing_input, _b64(signature)]).decode()
    resp = requests.post(TOKEN_URL, data={
        'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer',
        'assertion': assertion,
    }, timeout=TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()
    token = payload['access_token']
    with _lock:
        _token_cache[key] = (token, now + int(payload.get('expires_in', 3600)))
    return token


def send_messages(service_account_json, messages):
    """Send push messages.

    :param service_account_json: the Firebase service account JSON (string)
    :param messages: list of dicts with keys token, title, body, data (dict of str)
    :return: list of tokens Firebase reported as invalid (to deactivate)
    """
    if not service_account_json or not messages:
        return []
    try:
        service_account = json.loads(service_account_json)
        project_id = service_account['project_id']
        access_token = _access_token(service_account)
    except Exception:
        _logger.exception('FCM: invalid service account or token request failed')
        return []

    invalid = []
    session = requests.Session()
    session.headers.update({
        'Authorization': 'Bearer %s' % access_token,
        'Content-Type': 'application/json; UTF-8',
    })
    for msg in messages:
        body = {
            'message': {
                'token': msg['token'],
                'notification': {'title': msg['title'], 'body': msg['body'] or ''},
                'data': {k: str(v) for k, v in (msg.get('data') or {}).items()},
                'android': {'priority': 'high'},
                'apns': {'payload': {'aps': {'sound': 'default'}}},
            }
        }
        try:
            resp = session.post(SEND_URL % project_id, data=json.dumps(body), timeout=TIMEOUT)
        except requests.RequestException:
            _logger.warning('FCM: network error while sending', exc_info=True)
            continue
        if resp.status_code == 200:
            continue
        error = ''
        try:
            error = json.dumps(resp.json().get('error', {}))
        except ValueError:
            error = resp.text[:300]
        if resp.status_code == 404 or 'UNREGISTERED' in error or 'INVALID_ARGUMENT' in error:
            invalid.append(msg['token'])
        else:
            _logger.warning('FCM: send failed (%s): %s', resp.status_code, error)
    return invalid
