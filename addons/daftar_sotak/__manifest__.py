{
    "name": "Daftar Sotak (دفتر بصوتك)",
    "summary": "Voice-first poultry farm ledger and veterinary triage assistant",
    "version": "19.0.1.0.0",
    "category": "Agriculture",
    "author": "Daftar Sotak Team",
    "license": "LGPL-3",
    "depends": ["base", "mail", "web"],
    "data": [
        "security/daftar_security.xml",
        "security/ir.model.access.csv",
        "data/daftar_default_rules.xml",
        "views/daftar_views.xml",
        "views/daftar_menus.xml",
        "views/daftar_web_templates.xml",
    ],
    "demo": [
        "data/daftar_demo_data.xml",
    ],
    "installable": True,
    "application": True,
    "auto_install": False,
}
