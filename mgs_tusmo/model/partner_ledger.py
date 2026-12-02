from odoo import api, models


class MulticurrencyPartnerLedger(models.TransientModel):
    _inherit = "multicurrency.partnerledger"

    @api.onchange("summary")
    def _onchange_summary(self):
        # The option is hidden in summary mode, so a value ticked earlier must not apply
        if self.summary:
            self.display_zero_values = False
