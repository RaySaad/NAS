from . import models


def post_init_hook(env):
    # Populate reception candidates for arrivals recorded before this addon existed.
    env['manpower.incoming.worker'].search([('status', '=', 'arrived'), ('employee_id', '!=', False)])._sync_reception()
