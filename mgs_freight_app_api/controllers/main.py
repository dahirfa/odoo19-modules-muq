"""REST endpoints for the customer app: /api/app/v1/...

Authentication uses Odoo's own session: the app keeps the ``session_id``
cookie returned by /auth/login or /auth/verify and sends it on every call.
Every response is JSON: {"ok": true, "data": ...} or
{"ok": false, "error": {"code": "...", "message": "..."}}.
"""
import functools
import logging
import re

from odoo import http, _
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.http import content_disposition, request

from ..models.app_api import AppInputError
from ..models.res_users import AppCodeExpired, AppCodeLimit, AppCodeWait

_logger = logging.getLogger(__name__)

PREFIX = '/api/app/v1'
NOT_CUSTOMER = 'This app is for Maanshiil customers. Staff accounts cannot sign in here.'
RECEIPT_GONE = 'This receipt is no longer available.'


class ApiError(Exception):
    def __init__(self, status, code, message, extra=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}


def _ok(data=None, status=200):
    return request.make_json_response({'ok': True, 'data': data}, status=status)


def _error(status, code, message, extra=None):
    return request.make_json_response(
        {'ok': False, 'error': {'code': code, 'message': message, **(extra or {})}}, status=status)


def api_endpoint(func):
    """Turn exceptions into JSON errors so the app always gets the same shape."""
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except ApiError as e:
            return _error(e.status, e.code, e.message, e.extra)
        except AccessDenied as e:
            request.env.cr.rollback()
            return _error(401, 'access_denied', str(e) or _('Access denied.'))
        except AccessError:
            # Odoo's text names internal models and fields: log it, show something plain
            request.env.cr.rollback()
            _logger.warning('Customer app: access error on %s', request.httprequest.path, exc_info=True)
            return _error(403, 'forbidden', _('This information is not available for your account.'))
        except AppInputError as e:
            request.env.cr.rollback()
            return _error(400, 'invalid_request', str(e))
        except (UserError, ValidationError) as e:
            # Raised by Odoo with messages written for people
            request.env.cr.rollback()
            return _error(400, 'invalid_request', str(e))
        except ValueError:
            # Python's own parsing errors: never show their text
            request.env.cr.rollback()
            _logger.warning('Customer app: invalid input on %s', request.httprequest.path, exc_info=True)
            return _error(400, 'invalid_request', _('Some of the details sent are not valid. Please check them and try again.'))
        except Exception:
            request.env.cr.rollback()
            _logger.exception('Customer app API error on %s', request.httprequest.path)
            return _error(500, 'server_error', _('Something went wrong on our side. Please try again in a few minutes.'))
    return wrapper


def _body():
    if request.httprequest.mimetype == 'application/json':
        try:
            return request.get_json_data() or {}
        except ValueError:
            raise ApiError(400, 'invalid_json', _('The app sent a request the server could not read. Please update the app or try again.'))
    return dict(request.httprequest.form)


def _customer():
    """The signed-in portal user, or a 401/403."""
    uid = request.session.uid
    if not uid:
        raise ApiError(401, 'not_authenticated', _('Your session has ended. Please sign in again.'))
    user = request.env['res.users'].sudo().browse(uid)
    if not user.exists() or not user.active:
        raise ApiError(401, 'not_authenticated', _('Your session has ended. Please sign in again.'))
    if not user.share:
        raise ApiError(403, 'not_customer', _(NOT_CUSTOMER))
    return user


def _api():
    return request.env['mgs.app.api'].sudo()


ROUTE = dict(type='http', auth='public', csrf=False, sitemap=False, save_session=True)



class CustomerAppController(http.Controller):

    # ------------------------------------------------------------------
    # Auth (Odoo's own login, cooldown and email code)
    # ------------------------------------------------------------------
    @http.route(f'{PREFIX}/auth/login', methods=['POST'], **ROUTE)
    @api_endpoint
    def auth_login(self, **kw):
        body = _body()
        login = (body.get('login') or '').strip()
        password = body.get('password') or ''
        if not login or not password:
            raise ApiError(400, 'missing_credentials', _('Enter your email and password.'))
        if request.session.uid:
            request.session.logout(keep_db=True)
        credential = {'login': login, 'password': password, 'type': 'password'}
        try:
            request.session.authenticate(request.env, credential)
        except AccessDenied as e:
            raise ApiError(401, 'invalid_credentials', str(e) or _('Wrong email or password.'))

        if request.session.uid:
            user = request.env['res.users'].sudo().browse(request.session.uid)
            if not user.share:
                request.session.logout(keep_db=True)
                raise ApiError(403, 'not_customer', _(NOT_CUSTOMER))
            self._register_device(user, body, strict=False)
            return _ok({'status': 'authenticated', 'profile': _api().profile(user)})

        pre_uid = request.session.get('pre_uid')
        user = request.env['res.users'].sudo().browse(pre_uid)
        if not user.share:
            request.session.logout(keep_db=True)
            raise ApiError(403, 'not_customer', _(NOT_CUSTOMER))
        method = user._mfa_type()
        if method == 'totp_mail':
            timing = self._send_code(user, at_login=True)
            return _ok({'status': 'code_required', 'method': 'email', 'email': _mask_email(user.email), **timing})
        return _ok({'status': 'code_required', 'method': 'authenticator'})

    @http.route(f'{PREFIX}/auth/verify', methods=['POST'], **ROUTE)
    @api_endpoint
    def auth_verify(self, **kw):
        body = _body()
        pre_uid = request.session.get('pre_uid')
        if not pre_uid or request.session.uid:
            raise ApiError(400, 'no_pending_login', _('Please sign in again.'))
        code = re.sub(r'\s', '', str(body.get('code') or ''))
        if not code.isdigit():
            raise ApiError(400, 'invalid_code', _('Enter the 6-digit code from your email.'))
        user = request.env['res.users'].browse(pre_uid)
        try:
            with user._assert_can_auth(user=user.id):
                user._check_credentials({'type': user._mfa_type(), 'token': int(code)}, {'interactive': True})
        except AccessDenied as e:
            # keep the rate-limit log written by _check_credentials
            request.env.cr.commit()
            if isinstance(e, AppCodeLimit):
                raise ApiError(429, 'too_many_requests', str(e))
            if isinstance(e, AppCodeExpired):
                # 400, not 401: the app treats a 401 here as a signed-out session
                raise ApiError(400, 'code_expired', str(e))
            raise ApiError(401, 'invalid_code', str(e) or _('Wrong or expired code.'))
        request.session.finalize(request.env)
        request.update_env(user=request.session.uid)
        request.update_context(**request.session.context)
        user = request.env['res.users'].sudo().browse(request.session.uid)
        self._register_device(user, body, strict=False)
        return _ok({'status': 'authenticated', 'profile': _api().profile(user)})

    @http.route(f'{PREFIX}/auth/resend', methods=['POST'], **ROUTE)
    @api_endpoint
    def auth_resend(self, **kw):
        pre_uid = request.session.get('pre_uid')
        if not pre_uid or request.session.uid:
            raise ApiError(400, 'no_pending_login', _('Please sign in again.'))
        user = request.env['res.users'].sudo().browse(pre_uid)
        if user._mfa_type() != 'totp_mail':
            raise ApiError(400, 'not_email_code', _('This account uses an authenticator app for its code, not email.'))
        timing = self._send_code(user)
        return _ok({'status': 'code_sent', 'email': _mask_email(user.email), **timing})

    @http.route(f'{PREFIX}/auth/logout', methods=['POST'], **ROUTE)
    @api_endpoint
    def auth_logout(self, **kw):
        body = _body()
        if request.session.uid and body.get('push_token'):
            request.env['mgs.app.device'].sudo().search([
                ('user_id', '=', request.session.uid), ('token', '=', body['push_token'])]).write({'active': False})
        request.session.logout(keep_db=True)
        return _ok({'status': 'logged_out'})

    @http.route(f'{PREFIX}/auth/forgot', methods=['POST'], **ROUTE)
    @api_endpoint
    def auth_forgot(self, **kw):
        login = (_body().get('login') or '').strip()
        if not login:
            raise ApiError(400, 'missing_login', _('Enter your email.'))
        try:
            with request.env.cr.savepoint():
                request.env['res.users'].sudo().reset_password(login)
        except Exception:
            # Same answer whether the account exists or not
            _logger.info('Customer app: password reset not sent for %s', login)
        return _ok({'status': 'sent_if_account_exists'})

    @http.route(f'{PREFIX}/auth/password', methods=['POST'], **ROUTE)
    @api_endpoint
    def auth_password(self, **kw):
        user = _customer()
        body = _body()
        old, new = body.get('old_password') or '', body.get('new_password') or ''
        if not old or not new:
            raise ApiError(400, 'missing_password', _('Enter your current and new password.'))
        try:
            request.env['res.users'].with_user(user).change_password(old, new)
        except AccessDenied:
            # 400, not 401: the customer is still signed in, only the current password is wrong
            raise ApiError(400, 'wrong_password', _('Your current password is incorrect. Your password was not changed.'))
        # Same as Odoo's portal: refresh the session token so the customer stays signed in
        request.session.session_token = user.with_user(user)._compute_session_token(request.session.sid)
        return _ok({'status': 'password_changed'})

    def _send_code(self, user, at_login=False):
        """Email a code. Returns resend_after / expires_in (seconds) for app customers."""
        try:
            with request.env.cr.savepoint():
                user._send_totp_mail_code()
        except AppCodeWait as e:
            # At sign-in the code sent a moment ago still works: don't send another
            if not at_login:
                raise ApiError(429, 'resend_wait', str(e), {'retry_after': e.seconds})
            return user._app_code_timing()
        except AccessDenied as e:
            raise ApiError(429, 'too_many_requests', str(e))
        except UserError as e:
            raise ApiError(400, 'code_not_sent', str(e))
        return user._app_code_timing(fresh=True)

    def _register_device(self, user, body, strict=True):
        """Save the phone's push token. During sign-in this is best-effort:
        a token problem must never block the customer from getting in."""
        token = (body.get('push_token') or '').strip()
        if not token:
            return
        try:
            with request.env.cr.savepoint():
                request.env['mgs.app.device']._app_register(
                    user, token, body.get('platform'), body.get('device_name'), body.get('app_version'))
        except Exception:
            if strict:
                raise
            _logger.warning('Customer app: push token not saved for user %s', user.id, exc_info=True)

    # ------------------------------------------------------------------
    # App config (public)
    # ------------------------------------------------------------------
    @http.route(f'{PREFIX}/config', methods=['GET'], **ROUTE)
    @api_endpoint
    def config(self, version=None, **kw):
        return _ok(_api().config(version))

    # ------------------------------------------------------------------
    # Profile
    # ------------------------------------------------------------------
    @http.route(f'{PREFIX}/me', methods=['GET'], **ROUTE)
    @api_endpoint
    def me(self, **kw):
        return _ok(_api().profile(_customer()))

    @http.route(f'{PREFIX}/me', methods=['PUT', 'PATCH'], **ROUTE)
    @api_endpoint
    def me_update(self, **kw):
        return _ok(_api().update_profile(_customer(), _body()))

    # ------------------------------------------------------------------
    # Data (read-only)
    # ------------------------------------------------------------------
    @http.route(f'{PREFIX}/dashboard', methods=['GET'], **ROUTE)
    @api_endpoint
    def dashboard(self, **kw):
        return _ok(_api().dashboard(_customer()))

    @http.route(f'{PREFIX}/statement', methods=['GET'], **ROUTE)
    @api_endpoint
    def statement(self, currency=None, date_from=None, date_to=None, **kw):
        return _ok(_api().statement(_customer(), currency, date_from, date_to))

    @http.route(f'{PREFIX}/receipts', methods=['GET'], **ROUTE)
    @api_endpoint
    def receipts(self, search=None, date_from=None, date_to=None, offset=0, limit=20, **kw):
        return _ok(_api().receipts(_customer(), search, date_from, date_to, offset, limit))

    @http.route(f'{PREFIX}/receipts/<int:receipt_id>', methods=['GET'], **ROUTE)
    @api_endpoint
    def receipt(self, receipt_id, items='1', **kw):
        data = _api().receipt_detail(_customer(), receipt_id, include_items=str(items) not in ('0', 'false', 'no'))
        if data is None:
            raise ApiError(404, 'not_found', _(RECEIPT_GONE))
        return _ok(data)

    @http.route(f'{PREFIX}/receipts/<int:receipt_id>/items', methods=['GET'], **ROUTE)
    @api_endpoint
    def receipt_items(self, receipt_id, date_from=None, date_to=None, search=None, offset=0, limit=50, **kw):
        data = _api().receipt_items(_customer(), receipt_id, date_from, date_to, search, offset, limit)
        if data is None:
            raise ApiError(404, 'not_found', _(RECEIPT_GONE))
        return _ok(data)

    @http.route(f'{PREFIX}/deliveries', methods=['GET'], **ROUTE)
    @api_endpoint
    def deliveries(self, scope='all', offset=0, limit=20, **kw):
        return _ok(_api().deliveries(_customer(), scope, offset, limit))

    @http.route(f'{PREFIX}/deliveries/<int:delivery_id>', methods=['GET'], **ROUTE)
    @api_endpoint
    def delivery(self, delivery_id, **kw):
        customer = _customer()
        data = _api().delivery_detail(customer, delivery_id)
        if data is None:
            if _api().delivery_being_updated(customer, delivery_id):
                raise ApiError(404, 'being_updated', _('This delivery is being updated by Maanshiil. Please check again soon.'))
            raise ApiError(404, 'not_found', _('This delivery is no longer available.'))
        return _ok(data)

    # ------------------------------------------------------------------
    # Invoices (PDF of the customer's own posted invoices)
    # ------------------------------------------------------------------
    @http.route(f'{PREFIX}/invoices/<int:invoice_id>/pdf', methods=['GET'], **ROUTE)
    @api_endpoint
    def invoice_pdf(self, invoice_id, **kw):
        result = _api().invoice_pdf(_customer(), invoice_id)
        if result is None:
            raise ApiError(404, 'not_found', _('This invoice is no longer available.'))
        filename, content = result
        return request.make_response(content, headers=[
            ('Content-Type', 'application/pdf'),
            ('Content-Length', len(content)),
            ('Content-Disposition', content_disposition(filename, disposition_type='inline')),
        ])

    # ------------------------------------------------------------------
    # Push devices and notifications
    # ------------------------------------------------------------------
    @http.route(f'{PREFIX}/devices', methods=['POST'], **ROUTE)
    @api_endpoint
    def device_register(self, **kw):
        user = _customer()
        body = _body()
        if not (body.get('push_token') or '').strip():
            raise ApiError(400, 'missing_token', _('Notifications could not be set up on this phone. Please try again.'))
        self._register_device(user, body)
        return _ok({'status': 'registered'})

    @http.route(f'{PREFIX}/notifications', methods=['GET'], **ROUTE)
    @api_endpoint
    def notifications(self, offset=0, limit=20, **kw):
        from ..models.app_api import _page
        user = _customer()
        offset, limit = _page(offset, limit)
        Notification = request.env['mgs.app.notification'].sudo()
        domain = [('user_id', '=', user.id)]
        records = Notification.search(domain, offset=offset, limit=limit)
        return _ok({
            'items': records._to_api(),
            'total': Notification.search_count(domain),
            'unread': Notification.search_count(domain + [('is_read', '=', False)]),
            'offset': offset,
            'limit': limit,
        })

    @http.route(f'{PREFIX}/notifications/read', methods=['POST'], **ROUTE)
    @api_endpoint
    def notifications_read(self, **kw):
        user = _customer()
        body = _body()
        domain = [('user_id', '=', user.id), ('is_read', '=', False)]
        if not body.get('all'):
            ids = [int(i) for i in (body.get('ids') or []) if str(i).isdigit()]
            if not ids:
                raise ApiError(400, 'missing_ids', _('Choose which notifications to mark as read.'))
            domain.append(('id', 'in', ids))
        request.env['mgs.app.notification'].sudo().search(domain).write({'is_read': True})
        return _ok({'unread': request.env['mgs.app.notification'].sudo().search_count(
            [('user_id', '=', user.id), ('is_read', '=', False)])})

    @http.route(f'{PREFIX}/notifications/settings', methods=['GET'], **ROUTE)
    @api_endpoint
    def notification_settings(self, **kw):
        return _ok(_api().notification_settings(_customer()))

    @http.route(f'{PREFIX}/notifications/settings', methods=['PUT', 'PATCH'], **ROUTE)
    @api_endpoint
    def notification_settings_update(self, **kw):
        return _ok(_api().update_notification_settings(_customer(), _body()))


def _mask_email(email):
    if not email or '@' not in email:
        return ''
    name, domain = email.split('@', 1)
    return (name[0] + '•' * max(len(name) - 2, 1) + name[-1] if len(name) > 1 else name) + '@' + domain
