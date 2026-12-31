import re
from html import unescape

from odoo import api, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model
    def tagsan_footer_parts(self, footer):
        # a new line in the editor counts the same as "|"
        text = re.sub(r'(?i)<br[^>]*>|</p>|</div>', '|', str(footer or ''))
        text = unescape(re.sub(r'<[^>]+>', '', text))
        return [part.strip() for part in text.split('|') if part.strip()]