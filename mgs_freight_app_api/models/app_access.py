from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import email_normalize

ACCESS_STATES = [('none', 'No access'), ('invited', 'Invited'), ('active', 'Signed in')]


class ResPartner(models.Model):
    _inherit = 'res.partner'

    app_access_state = fields.Selection(
        ACCESS_STATES, string='App access', compute='_compute_app_access', search='_search_app_access_state',
        help="No access: no customer account yet. Invited: account created, the customer has not signed in yet. "
             "Signed in: the customer has signed in at least once (app or customer website).")
    app_last_signin = fields.Datetime('Last sign-in', compute='_compute_app_access')
    app_device_count = fields.Integer('Phones', compute='_compute_app_access')

    # ------------------------------------------------------------------
    # Who is a customer of the app company, and their accounts
    # ------------------------------------------------------------------
    @api.model
    def _app_customer_ids(self):
        """Customers of the app company: anyone with freight receipts there, plus the company's own
        top-level contacts (companies and people without a parent company), so a customer created by
        hand appears straight away. Vendors that are not customers, staff and the companies
        themselves are left out."""
        company = self.env['mgs.app.api'].sudo()._app_company()
        groups = self.env['freight.receipts'].sudo()._read_group(
            [('company_id', '=', company.id), ('customer_id', '!=', False)], ['customer_id'])
        partners = self.browse([c.id for (c,) in groups]).sudo().commercial_partner_id
        excluded = set(self.env['res.company'].sudo().search([]).partner_id.ids)
        staff = self.env['res.users'].sudo().with_context(active_test=False).search([('share', '=', False)])
        excluded |= set(staff.partner_id.ids)
        if 'hr.employee' in self.env:
            employees = self.env['hr.employee'].sudo().with_context(active_test=False).search([])
            excluded |= set(employees.work_contact_id.ids)
        partners |= self.sudo().search([
            ('company_id', '=', company.id),
            '|', ('is_company', '=', True), ('parent_id', '=', False),
            '|', ('customer_rank', '>', 0), ('supplier_rank', '=', 0),
            ('id', 'not in', list(excluded)),
        ])
        return partners.ids

    def _app_portal_users(self, active_only=True):
        """Portal users of these customers (their contact or its people), by commercial partner id."""
        Users = self.env['res.users'].sudo().with_context(active_test=active_only)
        users = Users.search([('partner_id', 'child_of', self.ids), ('share', '=', True)])
        by_customer = {}
        for user in users:
            key = user.partner_id.commercial_partner_id.id
            by_customer[key] = by_customer.get(key, Users.browse()) | user
        return by_customer

    def _compute_app_access(self):
        by_customer = self._app_portal_users()
        devices = self.env['mgs.app.device'].sudo()._read_group(
            [('user_id', 'in', [u.id for users in by_customer.values() for u in users])], ['user_id'], ['__count'])
        per_user = {user.id: count for user, count in devices}
        for partner in self:
            users = by_customer.get(partner.commercial_partner_id.id)
            if not users:
                partner.app_access_state = 'none'
                partner.app_last_signin = False
                partner.app_device_count = 0
                continue
            dates = [d for d in users.mapped('login_date') if d]
            partner.app_access_state = 'active' if dates else 'invited'
            partner.app_last_signin = max(dates) if dates else False
            partner.app_device_count = sum(per_user.get(u.id, 0) for u in users)

    def _search_app_access_state(self, operator, value):
        if operator not in ('=', '!=', 'in', 'not in'):
            raise UserError(_('Unsupported search on app access.'))
        values = {value} if isinstance(value, str) else set(value or [])
        if operator in ('!=', 'not in'):
            values = {state for state, _label in ACCESS_STATES} - values
        active, invited = set(), set()
        for user in self.env['res.users'].sudo().search([('share', '=', True)]):
            (active if user.login_date else invited).add(user.partner_id.commercial_partner_id.id)
        invited -= active
        ids = (invited if 'invited' in values else set()) | (active if 'active' in values else set())
        domain = [('commercial_partner_id', 'in', list(ids))]
        if 'none' in values:
            domain = ['|', ('commercial_partner_id', 'not in', list(active | invited))] + domain
        return domain

    # ------------------------------------------------------------------
    # Screen actions
    # ------------------------------------------------------------------
    @api.model
    def action_open_app_access(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('App Access'),
            'res_model': 'res.partner',
            'view_mode': 'list',
            'views': [(self.env.ref('mgs_freight_app_api.view_partner_app_access_list').id, 'list')],
            'search_view_id': [self.env.ref('mgs_freight_app_api.view_partner_app_access_search').id, 'search'],
            'domain': [('id', 'in', self._app_customer_ids())],
            'context': {'search_default_filter_no_access': 1, 'create': False},
            'help': _('<p class="o_view_nocontent_smiling_face">No customers of the app company yet</p>'),
        }

    def _check_app_manager(self):
        if not self.env.user.has_group('mgs_freight_app_api.group_app_manager'):
            raise UserError(_('Only Customer App administrators can give or remove app access.'))
        allowed = set(self._app_customer_ids())
        if any(p.id not in allowed for p in self):
            raise UserError(_('App access is only for customers of the company the app serves.'))

    def action_app_grant_access(self):
        """Give each selected customer a portal account on their existing contact and send the
        Maanshiil app invitation. Customers without a usable email are skipped and listed."""
        self._check_app_manager()
        Wizard = self.env['portal.wizard'].sudo()
        done, skipped = [], []
        for partner in self:
            if partner.app_access_state != 'none':
                skipped.append(_('%s (already has access)', partner.name))
                continue
            email = email_normalize(partner.email or '')
            if not email:
                skipped.append(_('%s (no valid email)', partner.name))
                continue
            wizard = Wizard.with_context(active_ids=partner.ids, active_model='res.partner').create({})
            line = wizard.user_ids.filtered(lambda l: l.partner_id == partner)
            try:
                with self.env.cr.savepoint():
                    line.with_context(mgs_app_invite=True).action_grant_access()
                done.append(partner.name)
            except UserError as e:
                skipped.append('%s (%s)' % (partner.name, e.args[0] if e.args else e))
        return self._app_access_result(_('App access given'), done, skipped)

    def action_app_resend_invitation(self):
        self._check_app_manager()
        done, skipped = [], []
        by_customer = self._app_portal_users()
        for partner in self:
            users = by_customer.get(partner.id)
            if not users:
                skipped.append(_('%s (no access yet)', partner.name))
                continue
            for user in users.filtered(lambda u: not u.login_date):
                user._app_send_invitation()
                done.append(partner.name)
            if users and all(u.login_date for u in users):
                skipped.append(_('%s (already signed in)', partner.name))
        return self._app_access_result(_('Invitation sent again'), done, skipped)

    def action_app_revoke_access(self):
        self._check_app_manager()
        by_customer = self._app_portal_users()
        done = []
        for partner in self:
            users = by_customer.get(partner.id)
            if users:
                users.sudo().write({'active': False})
                users.partner_id.sudo().write({'signup_type': False})
                self.env['mgs.app.device'].sudo().search([('user_id', 'in', users.ids)]).write({'active': False})
                done.append(partner.name)
        return self._app_access_result(_('App access removed'), done, [])

    def _app_access_result(self, title, done, skipped):
        lines = []
        if done:
            lines.append(_('%(count)s customer(s): %(names)s', count=len(done), names=', '.join(done)))
        if skipped:
            lines.append(_('Skipped: %s', '; '.join(skipped)))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': title, 'message': '. '.join(lines) or _('Nothing to do.'),
                'type': 'warning' if skipped else 'success', 'sticky': bool(skipped),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }


class PortalWizardUser(models.TransientModel):
    _inherit = 'portal.wizard.user'

    def _create_user(self):
        # The account belongs to the company the app serves
        if self.env.context.get('mgs_app_invite'):
            company = self.env['mgs.app.api'].sudo()._app_company()
            return super(PortalWizardUser, self.with_company(company))._create_user()
        return super()._create_user()

    def _send_email(self):
        if self.env.context.get('mgs_app_invite'):
            self.ensure_one()
            self.user_id.sudo()._app_send_invitation()
            return True
        return super()._send_email()


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _app_send_invitation(self):
        """The Maanshiil app invitation: store links, set-password link, how to sign in."""
        self.ensure_one()
        user = self.sudo()
        user.partner_id.signup_prepare()
        ICP = self.env['ir.config_parameter'].sudo()
        company = self.env['mgs.app.api'].sudo()._app_company()
        template = self.env.ref('mgs_freight_app_api.mail_template_app_invitation').sudo()
        template.with_context(
            lang=user.lang,
            app_company_name=company.name,
            app_email_from=company.email_formatted or user.company_id.email_formatted,
            app_signup_url=user.partner_id._get_signup_url(),
            app_url_android=ICP.get_param('mgs_app.store_url_android') or '',
            app_url_ios=ICP.get_param('mgs_app.store_url_ios') or '',
        ).send_mail(user.id, force_send=True)
