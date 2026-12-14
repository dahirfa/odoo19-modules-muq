from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
from dateutil.relativedelta import relativedelta

import logging
_logger = logging.getLogger(__name__)


class Trips_Switch_Wizard(models.TransientModel):
    _name = "trips.switch.wizard"
    _description = "Trips Switch Wizard"
    
    truck_id = fields.Many2one(string="Truck", comodel_name="truck.dispatch")
    distance = fields.Float(string="Weight/Distance/Days")
    
    
    def create_switch(self):
        """Create a switch record linked to the active trip, with all safety checks."""
        self.ensure_one()
        active_id = self.env.context.get("active_id")
        if not active_id:
            return

        load_line_dispatch = self.env["load.line.dispatch"].browse(active_id)

        if self.distance <= 0:
            raise ValidationError("The distance/weight/days value must be greater than zero.")

        existing_trucks = load_line_dispatch.switch_ids.mapped("truck_id.id")
        load_line_dispatch_truck = load_line_dispatch.truck_id
        
        if self.truck_id.id == load_line_dispatch_truck.id:
            raise ValidationError("The waybill truck and switch truck cannot be the same.")
        
        if self.truck_id.id in existing_trucks:
            raise ValidationError("This truck already exists in the switch lines for this trip.")
        
        total_distance = sum(load_line_dispatch.switch_ids.mapped("distance"))
        new_total = total_distance + self.distance

        if new_total > load_line_dispatch.tons:
            raise ValidationError(
                    "The total days/distance/weight in the switches (%.2f) "
                    "cannot be greater than the total days/distance/weight "
                    "in the Waybill (%.2f)."
                % (new_total, load_line_dispatch.tons)
            )

        self.env["load.line.dispatch.switch"].create({
            "load_line_dispatch_id": load_line_dispatch.id,
            "truck_id": self.truck_id.id,
            "distance": self.distance,
        })

        return {'type': 'ir.actions.act_window_close'}
    
    
    
    
    
    
    
    
    
    