"""National teams, for flag matchups (game-thumbs' `country` league) in international games of
sports game-thumbs has no league for: cricket ("New Zealand v Bangladesh - 1st T20"), rugby's
Nations Championship, lacrosse.

game-thumbs matches country names loosely ("SA" comes out as Saudi Arabia, "Kent" as
Kentucky), so a game only gets flags when both sides are on this list.
"""

from __future__ import annotations

import re

COUNTRIES = {
    "Afghanistan", "Albania", "Algeria", "Andorra", "Angola", "Argentina", "Armenia", "Australia", "Austria",
    "Azerbaijan", "Bahamas", "Bahrain", "Bangladesh", "Barbados", "Belarus", "Belgium", "Belize", "Benin",
    "Bermuda", "Bhutan", "Bolivia", "Bosnia and Herzegovina", "Botswana", "Brazil", "Bulgaria", "Burkina Faso",
    "Cameroon", "Canada", "Cape Verde", "Chile", "China", "Colombia", "Costa Rica", "Croatia", "Cuba", "Cyprus",
    "Czech Republic", "Czechia", "Denmark", "Dominican Republic", "DR Congo", "Ecuador", "Egypt", "El Salvador",
    "England", "Estonia", "Ethiopia", "Fiji", "Finland", "France", "Gabon", "Gambia", "Germany", "Ghana",
    "Gibraltar", "Greece", "Guatemala", "Guinea", "Haiti", "Honduras", "Hong Kong", "Hungary", "Iceland", "India",
    "Indonesia", "Iran", "Iraq", "Ireland", "Israel", "Italy", "Ivory Coast", "Jamaica", "Japan", "Kazakhstan",
    "Kenya", "Kosovo", "Kuwait", "Latvia", "Lebanon", "Liechtenstein", "Lithuania", "Luxembourg", "Malawi",
    "Malaysia", "Mali", "Malta", "Mexico", "Moldova", "Monaco", "Mongolia", "Montenegro", "Morocco", "Mozambique",
    "Namibia", "Nepal", "Netherlands", "New Zealand", "Nicaragua", "Niger", "Nigeria", "North Korea",
    "North Macedonia", "Northern Ireland", "Norway", "Oman", "Pakistan", "Panama", "Papua New Guinea", "Paraguay",
    "Peru", "Philippines", "Poland", "Portugal", "Qatar", "Romania", "Russia", "Rwanda", "Samoa", "San Marino",
    "Saudi Arabia", "Scotland", "Senegal", "Serbia", "Singapore", "Slovakia", "Slovenia", "South Africa",
    "South Korea", "Korea Republic", "Spain", "Sri Lanka", "Sudan", "Sweden", "Switzerland", "Syria", "Tahiti",
    "Taiwan", "Chinese Taipei", "Tanzania", "Thailand", "Tonga", "Trinidad and Tobago", "Tunisia", "Turkey",
    "Turkiye", "Uganda", "Ukraine", "United Arab Emirates", "UAE", "United States", "USA", "Uruguay", "Uzbekistan",
    "Vanuatu", "Venezuela", "Vietnam", "Wales", "Yemen", "Zambia", "Zimbabwe",
    # Not a country, but a national side: game-thumbs shows a lettered badge for it.
    "West Indies",
}
# "Georgia" is left out: far more often a US state or college ("Texas vs. Georgia").

_NORM = {c.lower(): c for c in COUNTRIES}

# Cricket's short forms, as in "Live 3rd ODI SA V BAN".
CRICKET_SHORT = {
    "SA": "South Africa", "BAN": "Bangladesh", "IND": "India", "PAK": "Pakistan", "AUS": "Australia",
    "NZ": "New Zealand", "ENG": "England", "SL": "Sri Lanka", "WI": "West Indies", "AFG": "Afghanistan",
    "ZIM": "Zimbabwe", "IRE": "Ireland", "SCO": "Scotland", "NED": "Netherlands", "NEP": "Nepal",
    "UAE": "United Arab Emirates", "USA": "United States", "NAM": "Namibia", "OMA": "Oman", "CAN": "Canada",
}


_YOUTH = re.compile(r"\s+U-?\d\d$", re.I)


def senior(name: str) -> str:
    """A youth team's country: "Canada U20" -> "Canada"."""
    return _YOUTH.sub("", name.strip())


def country(name: str | None) -> str | None:
    """The country a team name is ("new zealand" -> "New Zealand"), or None."""
    return _NORM.get((name or "").strip().lower())
