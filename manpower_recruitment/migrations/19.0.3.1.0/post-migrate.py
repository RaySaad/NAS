from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for visa in env['manpower.main.visa'].with_context(active_test=False).search([]):
        if visa.allocation_ids or not visa.nationality_id or not visa.job_title or not visa.destination:
            continue
        allocation = env['manpower.visa.allocation'].create({
            'main_visa_id': visa.id, 'nationality_id': visa.nationality_id.id,
            'job_title': visa.job_title, 'origin': visa.destination,
            'gender': visa.gender, 'religion': visa.religion,
            'worker_count': max(visa.worker_count, 1),
        })
        workers = visa.incoming_worker_ids.filtered(lambda w: not w.allocation_id
            and w.nationality_id == allocation.nationality_id and w.job_title == allocation.job_title)
        active_workers = workers.filtered(lambda w: w.status not in ('cancelled', 'visa_cancelled', 'replaced'))
        if len(active_workers) <= allocation.worker_count:
            workers.write({'allocation_id': allocation.id})
        visa.message_post(body=env._('Legacy header values were retained as an initial allocation. Review the complete visa allocations before the next MOFA import.'))
