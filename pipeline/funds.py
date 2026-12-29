"""The 30 funds this site follows: who runs them, what type they are, where the reports live.

The type is taken from the fund's own name or from what its manager states; where neither says, TYPE_NOTE gives the source.
To add a fund, add one line here. `page` is where the manager lists its reports and
`match` (optional) picks this fund's files when one page lists several funds.
"""

FUNDS = [
    # name, manager, type, page, match
    ("EKUSH Growth Fund", "Ekush", "growth", "https://ekushwml.com/fund/growth-fund", r"\bEGF"),
    ("IDLC Growth Fund", "IDLC", "growth", "https://idlcamc.com/idlc-growth-fund", r"growth\s*fund"),
    ("VIPB Growth Fund", "VIPB", "growth", "https://vipbamc.com/fund/vipb-growth-fund", None),
    ("VIPB Fixed Income Fund", "VIPB", "income", "https://vipbamc.com/fund/vipb-fixed-income-fund", None),
    ("EDGE AMC Growth Fund", "EDGE", "growth", "https://www.edgeamc.com/edge-amc-growth-fund", r"/EDGEAMCGF/"),
    ("VIPB Accelerated Income Unit Fund", "VIPB", "income", "https://vipbamc.com/fund/vipb-accelerated-income-unit-fund", None),
    ("VIPB NLI 1st Unit Fund", "VIPB", "growth", "https://vipbamc.com/fund/vipb-nli-1st-unit-fund", None),
    ("Investit Growth Fund", "Investit", "growth", "https://www.investitaml.com/funds", None),
    ("VIPB SEBL 1st Unit Fund", "VIPB", "growth", "https://vipbamc.com/fund/vipb-sebl-1st-unit-fund", None),
    ("EKUSH First Unit Fund", "Ekush", "balanced", "https://ekushwml.com/fund/first-unit-fund", r"\bEFUF"),
    ("VIPB Balanced Fund", "VIPB", "balanced", "https://vipbamc.com/fund/vipb-balanced-fund", None),
    ("EDGE Bangladesh Mutual Fund", "EDGE", "balanced", "https://www.edgeamc.com/edge-bangladesh-mutual-fund", r"/EDGEBDMF/"),
    ("EDGE Al-Amin Shariah Consumer Fund", "EDGE", "shariah", "https://www.edgeamc.com/edge-alamin-shariah-consumer-fund", r"/EDGEALAMIN/"),
    ("UCB Taqwa Growth Fund", "UCB", "shariah", "https://admin.ucbasset.com/api/funds?populate=*", r"UCBTGF"),
    ("Shanta First Income Unit Fund", "Shanta", "income", "https://www.shanta-aml.com/our-funds/shanta-first-income-unit-fund", r"SFIUF"),
    ("Shanta Amanah Shariah Fund", "Shanta", "shariah", "https://www.shanta-aml.com/our-funds/shanta-amanah-shariah-fund", r"SASF"),
    ("IDLC Balanced Fund", "IDLC", "balanced", "https://idlcamc.com/idlc-balanced-fund", r"balanced\s*fund"),
    ("IDLC Asset Management Shariah Fund", "IDLC", "shariah", "https://idlcamc.com/idlc-am-shariah-fund", r"shariah\s*fund"),
    ("LankaBangla 1st Balanced Unit Fund", "LankaBangla", "balanced", "https://lbamcl.com/investor-relations/", r"LB1stBUF"),
    ("LB Gratuity Wealth Builder Fund", "LankaBangla", "balanced", "https://lbamcl.com/investor-relations/", r"LBGWBF"),
    ("LB Gratuity Opportunities Fund", "LankaBangla", "balanced", "https://lbamcl.com/investor-relations/", r"LBGOF"),
    ("CWT Emerging Bangladesh First Growth Fund", "CWT", "growth", "https://www.cwtamc.com/cwt-emerging-bangladesh-first-growth-fund-cwtebfgf/", None),
    ("CWT Sadharan Bima Growth Fund", "CWT", "growth", "https://www.cwtamc.com/cwt-sadharan-bima-growth-fund-cwtsbgf/", None),
    ("CWT Community Bank Shariah Fund", "CWT", "shariah", "https://www.cwtamc.com/cwt-community-bank-shariah-fund/", None),
    ("BCB ICL Growth Fund", "ICL", "growth", "https://www.impresscapital.com/investor-relations.php?id=1", r"BCB\s*ICL"),
    ("Esquire ICL Apparel Fund", "ICL", "growth", "https://www.impresscapital.com/investor-relations.php?id=1", r"Esquire"),
    ("ICL Balanced Fund", "ICL", "balanced", "https://www.impresscapital.com/investor-relations.php?id=1", r"ICL Balanced"),
    ("SAML Income Unit Fund", "Shahjalal", "income", "https://shahjalalasset.com/saml_income_unit_fund", None),
    ("LankaBangla Al-Arafah Shariah Unit Fund", "LankaBangla", "shariah", "https://lbamcl.com/investor-relations/", r"LBASUF"),
    ("ICL INCTL Shariah Fund", "ICL", "shariah", "https://www.impresscapital.com/investor-relations.php?id=1", r"INCTL"),
]

NAMES = [f[0] for f in FUNDS]
MANAGER = {f[0]: f[1] for f in FUNDS}
TYPE = {f[0]: f[2] for f in FUNDS}

BOTH, ONE = "the fund comparison sites Bini and ReturnKoto", "the fund comparison site ReturnKoto"
TYPE_NOTE = {
    "VIPB NLI 1st Unit Fund": BOTH, "VIPB SEBL 1st Unit Fund": BOTH, "EKUSH First Unit Fund": BOTH,
    "Esquire ICL Apparel Fund": ONE, "LB Gratuity Wealth Builder Fund": ONE, "LB Gratuity Opportunities Fund": ONE,
}
