{
    'author': "Fakhraddin A. Sa'ad",
    'name': 'Manpower Housing Reception',
    'version': '19.0.1.0.0',
    'summary': 'Receive arrived workers into assigned housing without HR approval',
    'license': 'LGPL-3',
    'depends': ['manpower_workforce', 'manpower_recruitment'],
    'data': ['security/ir.model.access.csv', 'security/rules.xml', 'views/reception.xml'],
    'post_init_hook': 'post_init_hook',
    'installable': True,
}
