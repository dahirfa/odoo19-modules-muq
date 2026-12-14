from odoo import models, fields, api

class ResCompany(models.Model):
    _inherit = 'res.company'

    transport_product_id =fields.Many2one('product.product',domain=[('type', '=', 'service')])
    commision_product_id =fields.Many2one('product.product',domain=[('type', '=', 'service')])
    transport_analytic_plan_id =fields.Many2one('account.analytic.plan')
class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    transport_product_id =fields.Many2one('product.product', readonly=False,domain=[('type', '=', 'service')],related='company_id.transport_product_id')
    commision_product_id =fields.Many2one('product.product', readonly=False,domain=[('type', '=', 'service')],related='company_id.commision_product_id')
    transport_analytic_plan_id =fields.Many2one('account.analytic.plan',readonly=False,related='company_id.transport_analytic_plan_id')



    @api.model
    def set_values(self):
        res = super(ResConfigSettings, self).set_values()
        self.env['ir.config_parameter'].sudo().set_param('mgs_transportation_trojan.transport_product_id',self.transport_product_id.id)
        self.env['ir.config_parameter'].sudo().set_param('mgs_transportation_trojan.commision_product_id',self.commision_product_id.id)
        self.env['ir.config_parameter'].sudo().set_param('mgs_transportation_trojan.transport_analytic_plan_id',self.transport_analytic_plan_id.id)