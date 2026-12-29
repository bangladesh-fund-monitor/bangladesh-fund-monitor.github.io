"""Which logo belongs to which security or fund.

Files live in site/logos/, named by exchange code (BRACBANK.png), manager (m_VIPB.png) or bank (b_MTB.png).
They were taken from the companies' own websites and checked by eye. A new company shows a plain icon
until a logo is added here: save a square PNG as site/logos/CODE.png and nothing else is needed.
"""
import re

from .cache import ROOT

FOLDER = ROOT / "site" / "logos"
BY_NAME = [
    (r"^Renata Pref", "RENATA"), (r"^Vanguard AML", "VAML"), (r"^SEML", "SEML"), (r"^(LR Global|MBL 1st|Green Delta Mutual)", "LRG"), (r"^CAPM", "b_CAPM"),
    (r"^EDGE ", "m_EDGE"), (r"^Ekush ", "m_Ekush"), (r"^Midland Bank", "MIDLANDBNK"), (r"^LankaBangla", "m_LankaBangla"), (r"^Craftsman", "b_CRAFT"),
    (r"^BRAC Bank", "BRACBANK"), (r"City Bank", "CITYBANK"), (r"Jamuna Bank", "JAMUNABANK"), (r"Mutual Trust Bank|\bMTB\b", "b_MTB"), (r"Trust Bank", "TRUSTBANK"),
    (r"^Beximco Green", "BEXIMCO"), (r"^AIBL|Al-Arafah", "b_AIBL"), (r"^IBBL|^Islami Bank", "b_IBBL"), (r"Premier Bank", "b_PREMIER"), (r"Southeast Bank", "b_SEBL"),
    (r"NCC Bank", "b_NCC"), (r"Meghna Bank", "b_MEGHNA"), (r"Community Bank", "b_COMMUNITY"), (r"Dhaka Bank", "DHAKABANK"), (r"Ceylon", "b_COMBANK"), (r"DBH", "b_DBH"),
    (r"Prime Bank", "PRIMEBANK"), (r"Eastern Bank", "EBL"), (r"Bank Asia", "BANKASIA"),
]


def logo_for(name, cls=None, code=None):
    """File name of the logo without its ending, or None."""
    if code and (FOLDER / f"{code}.png").exists():
        return code
    if cls == "Govt Securities":
        return "b_BB"  # Bangladesh Bank issues and settles government securities
    found = next((logo for pattern, logo in BY_NAME if re.search(pattern, name)), None)
    return found if found and (FOLDER / f"{found}.png").exists() else None


def manager_logo(manager):
    return f"m_{manager}" if (FOLDER / f"m_{manager}.png").exists() else None
