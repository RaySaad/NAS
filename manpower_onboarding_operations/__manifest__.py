{
    'author': "Fakhraddin A. Sa'ad",
    'name': 'Manpower Onboarding Operations',
    'version': '19.0.1.0.1',
    'summary': 'Activity permissions, clinic referrals and controlled employee updates',
    'license': 'LGPL-3',
    'depends': ['manpower_recruitment', 'base_iban'],
    'data': ['security/groups.xml', 'security/ir.model.access.csv', 'security/rules.xml',
             'views/onboarding.xml', 'views/referral.xml', 'report/medical.xml'],
    'installable': True,
}
