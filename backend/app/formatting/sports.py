"""Pull league and teams out of sports listings.

Guide data usually says things like title "NBA Basketball", subtitle "Lakers at Celtics",
or title "College Football: Alabama at Georgia". This finds the league (as a game-thumbs
league code) and the two teams so templates and artwork URLs can use them.

"A at B" / "A @ B" means A is the away team. "A vs B" / "A v B" is read as home team
first, the usual convention for soccer listings.
"""

from __future__ import annotations

import dataclasses
import datetime
import functools
import re
from dataclasses import dataclass

from ..sportsdata import teamindex
from . import countries
from .needles import Finder

# Categories that make a listing a sports one (the Sports format's rule, and the condition for
# telling the league from the team names).
SPORTS_CATEGORIES = [
    "sports", "sport", "sports event", "sports talk", "football", "basketball", "baseball", "hockey",
    "ice hockey", "soccer", "tennis", "golf", "boxing", "mma", "wrestling", "motorsports", "racing", "auto racing",
    "volleyball", "rugby", "cricket", "lacrosse", "softball", "pickleball", "fishing", "bowling", "billiards",
]

# Sports with World Cups of their own: "IBU World Cup Biathlon" is no FIFA World Cup.
_OTHER_WORLD_CUPS = (
    r"(?:ski|skiing|alpine|biathlon|snowboard|freestyle|nordic|cross-country|luge|bobsle(?:igh|d)|"
    r"skeleton|IBSF|IBU|FIS|cyclo-?cross|cycling|FEI|jumping|equestrian|dressage|climbing|gymnastics|"
    r"fencing|archery|shooting|swimming|diving|canoe|kayak|rowing|triathlon|skating|curling|"
    r"darts|squash|judo|wrestling|weightlifting|sailing|polo|hockey)")
# A name other sports share ("Gold Cup" is a horse race too): football only when the listing says so.
_FOOTBALL = r"(?=.*\b(?:soccer|football)\b)"

# (game-thumbs code, display name, patterns matched against title, subtitle and categories).
# The first match wins. An empty code is a sport or league game-thumbs has no art for; it is
# listed so a look-alike further down ("Premier League", "World Cup") doesn't claim it.
LEAGUES: list[tuple[str, str, str]] = [
    # Cricket: The Hundred has art; other cricket doesn't (game-thumbs can't find those teams).
    ("", "Poker", r"\bpoker\b|\bWPT\b|\bWSOP\b"),
    ("the100w", "The Hundred (Women's)", r"\bThe Hundred\b.*\bWomen'?s\b"),
    ("the100m", "The Hundred", r"\bThe Hundred\b"),
    ("ipl", "Indian Premier League", r"\bIPL\b|Indian Premier League"),
    # Not women's rugby or football of the same name.
    ("", "Women's Premier League", r"(?:\bWomen'?s Premier League\b|\bWPL\b)(?=.*\bcricket\b)|\bTATA WPL\b"
                                   r"|\bcricket\b.*\b(?:Women'?s Premier League|WPL)\b"),
    ("", "Women's Big Bash League", r"Women'?s Big Bash|\bWBBL\b|\bBig Bash\b.*\bWomen'?s\b"),
    ("bbl", "Big Bash League", r"(?<!Nashville's )\bBig Bash\b|\bBBL\b"),
    ("psl", "Pakistan Super League", r"Pakistan Super League|\bPSL\b"),
    ("sa20", "SA20", r"\bSA20\b"),
    ("cpl", "Caribbean Premier League", r"Caribbean Premier League|\bCPL\b"),
    ("t20blast", "T20 Blast", r"\bT20 Blast\b|Vitality Blast"),
    ("mlc", "Major League Cricket", r"Major League Cricket"),
    # Other cricket: international games get flags (see countries.py), the rest no art.
    ("", "Cricket", r"\bcricket\b|\b(?:IL)?T20\b|\bODI\b"),
    # Rugby, ahead of "Premier League" and "World Cup" look-alikes.
    ("", "Premiership Women's Rugby", r"Premiership Women'?s Rugby"),
    ("prem", "Premiership Rugby", r"Premiership Rugby|\bPREM Rugby\b|Gallagher Premiership"),
    ("", "Women's Six Nations", r"Women'?s Six Nations|Six Nations\b.*\bWomen'?s\b"),
    ("6n", "Six Nations", r"\bSix Nations\b|\b6 Nations\b"),
    ("", "Rugby League World Cup", r"Rugby League World Cup"),
    # Australian leagues, the women's first. The AFL isn't America's arena or 1960s one.
    ("", "State of Origin", r"\bState of Origin\b"),
    ("", "NRLW", r"\bNRLW\b|\bNRL\b.*\bWomen'?s\b"),
    ("nrl", "NRL", r"\bNRL\b|\bNational Rugby League\b"),
    ("", "Arena Football", r"\barena football\b"),
    ("", "AFLW", r"\bAFLW\b|\bAFL\b.*\bWomen'?s\b"),
    ("afl", "AFL", r"(?<!196\d )\bAFL\b(?!-CIO)(?!.*\b(?:NFL|american football)\b)|\bAustralian Football League\b"),
    ("", "WNBL", r"\bWNBL\b"),
    ("nbl", "NBL", r"(?<!NZ )(?<!Zealand )(?<!Sal's )\bNBL\b(?! Canada)"),
    ("", "Super Netball", r"\bSuper Netball\b"),
    ("", "Pro Kabaddi League", r"\bPro Kabaddi\b|\bPKL\b(?=.*\bkabaddi\b)"),
    ("", "Women's Rugby World Cup", r"Women'?s Rugby World Cup"),
    ("rwc", "Rugby World Cup", r"Rugby World Cup"),
    ("urc", "United Rugby Championship", r"United Rugby Championship|\bURC\b"),
    ("", "Rugby Nations Championship", r"\bNations Championship\b"),
    # Scottish football, ahead of the English names it shares words with.
    ("scup", "Scottish Cup", r"Scottish Cup|Scottish FA Cup"),
    ("slcup", "Scottish League Cup", r"Scottish League Cup|Premier Sports Cup"),
    ("sch", "Scottish Championship", r"Scottish Championship"),
    ("sl1", "Scottish League One", r"Scottish League (?:One|1)\b"),
    ("sl2", "Scottish League Two", r"Scottish League (?:Two|2)\b"),
    ("spfl", "Scottish Premiership", r"Scottish Prem\w*|\bSPFL\b"),
    # English football below the Premier League.
    ("championship", "EFL Championship", r"\bC'Ship\b|\bEFL CShip\b|EFL Championship|Sky Bet Championship"
                                         r"|\bEFL\b.*\bThe Championship\b"),
    ("", "League One Volleyball", r"\bLeague One Volleyball\b|\bLOVB\b"),
    ("league-one", "EFL League One", r"\bLeague (?:One|1)\b"),
    ("league-two", "EFL League Two", r"\bLeague (?:Two|2)\b"),
    ("engleaguecup", "EFL Cup", r"\bEFL Cup\b|Carabao Cup|\bLeague Cup\b"),
    ("engfa", "FA Cup", r"(?<!Women's )\bFA Cup\b"),
    ("", "EFL", r"\bEFL\b"),  # "EFL 26/27: Birmingham v Bolton": which division isn't said (see _efl_division)
    ("wnba", "WNBA", r"\bWNBA\b"),
    ("nbag", "NBA G League", r"\bG League\b"),
    ("nba", "NBA", r"\bNBA\b"),
    ("nfl", "NFL", r"\bNFL\b"),
    ("ufl", "UFL", r"\bUFL\b"),
    ("cfl", "CFL", r"\bCFL\b|Canadian Football"),
    ("wbc", "World Baseball Classic", r"\bWorld Baseball Classic\b"),
    # The World Series, but not Little League's or college's. (The match is empty, so "World Series"
    # isn't taken for the league's name.)
    ("mlb", "MLB", r"\bMLB\b|Major League Baseball|^(?!.*\b(?:college|little league|youth|NCAA|softball)\b)"
                   r"(?=.*\bWorld Series\b)(?=.*\bbaseball\b)"),
    ("milb", "MiLB", r"\bMiLB\b|Minor League Baseball"),
    ("nhl", "NHL", r"\bNHL\b"),
    ("ahl", "AHL", r"\bAHL\b"),
    ("pwhl", "PWHL", r"\bPWHL\b"),
    ("ncaaw", "NCAA Women's Basketball", r"women'?s college basketball|NCAA women'?s basketball"),
    ("ncaam", "NCAA Men's Basketball", r"college basketball|NCAA (?:men'?s )?basketball|march madness|\bNCAAB\b"),
    ("ncaaf", "NCAA Football", r"college football|NCAA football|\bNCAAF\b|\bCFP\b"),
    ("ncaabb", "NCAA Baseball", r"college baseball"),
    ("ncaawh", "NCAA Women's Hockey", r"women'?s college hockey"),
    ("ncaah", "NCAA Hockey", r"college hockey"),
    ("ncaaws", "NCAA Women's Soccer", r"women'?s college soccer|NCAA women'?s soccer"),
    ("ncaas", "NCAA Men's Soccer", r"college soccer|NCAA (?:men'?s )?soccer"),
    ("ncaawwp", "NCAA Women's Water Polo", r"women'?s college water polo"),
    ("ncaawp", "NCAA Men's Water Polo", r"college water polo"),
    ("ncaawlax", "NCAA Women's Lacrosse", r"women'?s college lacrosse"),
    ("ncaalax", "NCAA Men's Lacrosse", r"college lacrosse"),
    ("ncaasbw", "NCAA Softball", r"college softball"),
    ("ncaawfh", "NCAA Field Hockey", r"college field hockey"),
    ("ncaawvb", "NCAA Women's Volleyball", r"women'?s college volleyball|NCAA women'?s volleyball"),
    ("ncaavb", "NCAA Men's Volleyball", r"college volleyball|NCAA (?:men'?s )?volleyball"),
    ("", "High School", r"\bhigh school\b"),
    ("", "TGL", r"\bW?TGL\b"),
    ("mls", "MLS", r"\bMLS\b|Major League Soccer"),
    # ESPN league ids. The women's first: most clubs play in both.
    ("aus.w.1", "A-League Women", r"\bA-?League Women(?:'?s)?\b|\bWomen'?s A-?League\b"),
    ("aus.1", "A-League", r"\bA-?League\b"),
    ("ind.1", "Indian Super League", r"\bIndian Super League\b|\bHero ISL\b"),  # ESPN league id
    ("", "I-League", r"(?<![\w-])I-League\b"),
    # Super cups before their leagues: Inter and Lazio both play in Serie A, but "Italian Super Cup
    # Soccer" isn't a Serie A game. ESPN league ids (no ESPN league for the Saudi one).
    ("ita.super_cup", "Italian Super Cup", r"Italian Super ?Cup|Supercoppa(?: Italiana)?"),
    ("esp.super_cup", "Spanish Super Cup", r"Spanish Super ?Cup|Supercopa(?: de Espa[nñ]a)?"),
    ("ksa.super_cup", "Saudi Super Cup", r"Saudi Super ?Cup"),
    ("ksa.1", "Saudi Pro League", r"Saudi (?:Pro )?League|Roshn Saudi"),  # ESPN league id
    ("usa.nwsl", "NWSL", r"\bNWSL\b"),  # ESPN league id; game-thumbs looks those up directly
    ("epl", "English Premier League", r"(?<!Welsh )(?<!Irish )(?<!Bowls )Premier League(?! Darts)|\bEPL\b|\bPL\b|\bPrem Classics\b"),
    ("uefa", "UEFA Champions League", r"Champions League|\bUCL\b"),
    ("europa", "UEFA Europa League", r"Europa League|\bUEL\b"),
    ("segunda", "Segunda División", r"Segunda Divisi[oó]n|La ?Liga ?2\b|LaLiga Hypermotion"),
    ("copadelrey", "Copa del Rey", r"Copa del Rey"),
    ("laliga", "La Liga", r"La ?Liga|Spanish Primera"),
    ("ned.1", "Eredivisie", r"\bEredivisie\b"),  # ESPN league id
    ("bundesliga", "Bundesliga", r"\bBundesliga\b|\bB'Liga\b"),
    ("seriea", "Serie A", r"\bSerie A\b"),
    ("ligue1", "Ligue 1", r"\bLigue 1\b"),
    # International football. The tournaments (TOURNAMENTS below) have their own art where
    # game-thumbs has them (ESPN league ids); an empty code gets flags when both sides are
    # countries (see parse_sports). Other sports' World Cups aren't football at all.
    ("fifa.wworld.u17", "FIFA U-17 Women's World Cup", r"women'?s\b.*\bU-?17 World Cup|U-?17 Women'?s World Cup"),
    ("fifa.world.u17", "FIFA U-17 World Cup", r"\bU-?17 World Cup"),
    ("", "FIFA U-20 Women's World Cup", r"women'?s\b.*\bU-?20 World Cup|U-?20 Women'?s World Cup"),
    ("fifa.world.u20", "FIFA U-20 World Cup", r"\bU-?20 World Cup"),
    ("", "FIFA Youth World Cup", r"\bU-?\d\d (?:Women'?s )?World Cup"),
    ("fifa.cwc", "FIFA Club World Cup", r"Club World Cup"),
    ("fifa.wwc", "FIFA Women's World Cup", r"(?:FIFA )?Women'?s World Cup"),
    # Other sports' World Cups by name. (Empty matches: "FIS World Cup Alpine Skiing" is the event's.)
    *(("", name, rf"^(?!.*\bFIFA\b)(?=.*\bWorld Cup\b)(?=.*(?:{words}))") for name, words in (
        ("FIS Ski Jumping World Cup", r"\bski jumping\b"),
        ("FIS Cross-Country World Cup", r"\bcross-country ski"),
        ("FIS Freestyle Ski World Cup", r"\bfreestyle ski"),
        ("FIS Snowboard World Cup", r"\bsnowboard"),
        ("FIS Nordic Combined World Cup", r"\bnordic combined\b"),
        ("FIS Alpine Ski World Cup", r"\balpine\b"),
        ("IBU Biathlon World Cup", r"\bbiathlon\b"),
        ("IBSF World Cup", r"\bIBSF\b|\bbobsle(?:igh|d)|\bskeleton\b"),
        ("FIL Luge World Cup", r"\bluge\b"),
        ("UCI Cyclo-Cross World Cup", r"\bcyclo-?cross\b"),
        ("UCI Mountain Bike World Cup", r"\bmountain bik"),
        ("FEI Jumping World Cup", r"\bFEI\b.*\bjumping\b|\bjumping\b.*\bFEI\b"),
        ("ISU Speed Skating World Cup", r"\bspeed skating\b"),
    )),
    ("", "World Cup", rf"^(?!.*\bFIFA\b).*(?:\b{_OTHER_WORLD_CUPS}\b.*\bWorld Cup\b|\bWorld Cup\b.*\b{_OTHER_WORLD_CUPS}\b)"
                      r"|World Cup of Hockey"),
    ("worldcup", "FIFA World Cup", r"World Cup|\bWCQ\b"),
    ("", "FIFA Confederations Cup", r"Confederations Cup"),
    ("uefa.weuro", "UEFA Women's Euro", rf"UEFA Women'?s Euro|\bWEURO\b|Women'?s Euro(?:pean Championship)?\b{_FOOTBALL}"),
    ("uefa.euro", "UEFA Euro", rf"UEFA Euro\b|UEFA European Championship|\bEuro ?(?:19|20)\d\d\b{_FOOTBALL}"
                               rf"|European Championship{_FOOTBALL}"),
    ("", "UEFA Women's Nations League", rf"UEFA Women'?s Nations League|Women'?s Nations League{_FOOTBALL}"),
    ("uefa.nations", "UEFA Nations League", r"UEFA Nations League"),
    ("concacaf.nations.league", "CONCACAF Nations League", r"CONCACAF Nations League"),
    ("concacaf.w.gold", "CONCACAF W Gold Cup", r"\bW Gold Cup\b"),
    ("concacaf.gold", "CONCACAF Gold Cup", rf"CONCACAF Gold Cup|\bGold Cup\b{_FOOTBALL}"),
    ("concacaf.womens.championship", "CONCACAF W Championship", r"CONCACAF W(?:omen'?s)? Championship"),
    ("conmebol.america.femenina", "Copa América Femenina", r"Copa Am[eé]rica Femenina"),
    ("conmebol.america", "Copa América", r"Copa Am[eé]rica"),
    ("", "Women's Africa Cup of Nations", r"Women'?s Africa Cup of Nations|\bWAFCON\b"),
    ("caf.nations", "Africa Cup of Nations", r"Africa Cup of Nations|\bAFCON\b"),
    ("", "AFC Women's Asian Cup", r"Women'?s Asian Cup"),
    ("afc.asian.cup", "AFC Asian Cup", r"\bAsian Cup\b"),
    ("fifa.w.olympics", "Women's Olympic Football Tournament",
     r"Olympic\w*\b.*\bWomen'?s (?:Soccer|Football)|Women'?s Olympic (?:Soccer|Football)|Olympic (?:Soccer|Football)\b.*\bWomen'?s"),
    ("fifa.olympics", "Men's Olympic Football Tournament",
     r"Olympic\w* (?:Men'?s )?(?:Soccer|Football)|Men'?s Olympic (?:Soccer|Football)"),
    ("fifa.shebelieves", "SheBelieves Cup", r"SheBelieves Cup"),
    ("fifa.shebelieves", "HerLENS Cup", r"HerLENS Cup"),  # what ESPN calls the SheBelieves Cup now
    ("", "Arnold Clark Cup", r"Arnold Clark Cup"),
    ("", "Finalissima", r"Finalissima"),
    ("", "Tournoi de France", r"Tournoi de France"),
    ("", "Pinatar Cup", r"Pinatar Cup"),
    ("country", "Women's International Friendly",
     r"Women'?s International (?:Soccer |Football )?Friendl\w*|International (?:Soccer |Football )?Friendl\w*.*\bWomen'?s\b"),
    ("country", "International Friendly", r"International (?:Soccer |Football )?Friendl\w*|\bFriendly International\b"),
    ("ufc", "UFC", r"\bUFC\b"),
    ("pfl", "PFL", r"\bPFL\b"),
    ("boxing", "Boxing", r"\bBoxing\b"),
    # Not a club's cup tie ("Sheffield United Cup ..."): nothing, or only these words, before it.
    ("", "United Cup", r"(?:^|[^\w\s]\s*|\b(?:the|live|tennis|(?:19|20)\d\d)\s+)United Cup\b"),
    ("iihf", "IIHF World Junior Championship", r"\bIIHF (?:Ice Hockey )?World Juniors?(?: Championships?)?\b"
                                               r"|\bWorld Junior (?:Ice )?Hockey Championships?\b|\bWorld Juniors\b(?=.*\bhockey\b)"),
    ("atp", "ATP Tour", r"\bATP\b"),
    ("wta", "WTA Tour", r"\bWTA\b"),
    ("nll", "NLL", r"\bNLL\b"),
]
_LEAGUE_RES = [(code, name, re.compile(pat, re.I)) for code, name, pat in LEAGUES]
_LEAGUE_FINDER = Finder(_LEAGUE_RES, lambda league: league[2])

# National-team tournaments (football unless _SPORT_OF_NAME says), and the Club World Cup: {league_title} is the tournament's name and
# the year the listing gives ("2026 CONCACAF W Championship"), with no sport after it. The value is
# the league of its qualifiers (art and ESPN), by confederation for the World Cups; empty for
# flags. Leagues proper (the Champions League) and friendlies aren't tournaments.
_CONFEDERATIONS = ("uefa", "concacaf", "conmebol", "caf", "afc", "ofc")
TOURNAMENTS: dict[str, str | dict[str, str]] = {
    "FIFA World Cup": {c: f"fifa.worldq.{c}" for c in _CONFEDERATIONS},
    "FIFA Women's World Cup": {"uefa": "fifa.wworldq.uefa"},
    "UEFA Euro": "uefa.euroq",
    "Africa Cup of Nations": "caf.nations_qual",
    "AFC Asian Cup": "afc.cupq",
    "CONCACAF Nations League": "concacaf.nations.league_qual",
    **{name: "" for name in (
        "FIFA U-17 Women's World Cup", "FIFA U-17 World Cup", "FIFA U-20 Women's World Cup", "FIFA U-20 World Cup",
        "FIFA Youth World Cup", "FIFA Club World Cup", "FIFA Confederations Cup", "UEFA Women's Euro",
        "UEFA Women's Nations League", "UEFA Nations League", "CONCACAF W Gold Cup", "CONCACAF Gold Cup",
        "CONCACAF W Championship", "Copa América Femenina", "Copa América", "Women's Africa Cup of Nations",
        "AFC Women's Asian Cup", "Women's Olympic Football Tournament", "Men's Olympic Football Tournament",
        "SheBelieves Cup", "HerLENS Cup", "Arnold Clark Cup", "Finalissima", "Tournoi de France", "Pinatar Cup",
        "United Cup", "IIHF World Junior Championship", "World Baseball Classic")},
}
# Named with the year after, as UEFA does: "UEFA Euro 2028".
_YEAR_AFTER = {"UEFA Euro", "UEFA Women's Euro"}
_YEAR = re.compile(r"\b(?:19|20)\d\d(?:[-/](?:19|20)?\d\d)?\b")
_QUALIFYING = re.compile(r"\bqualif\w*|\bWCQ\b", re.I)
_CONFEDERATION = re.compile(r"\b(" + "|".join(_CONFEDERATIONS) + r")\b", re.I)
# The leagues tournaments and their qualifiers use (seasons of a calendar year, ESPN lookups).
TOURNAMENT_LEAGUES = {code for code, name, _ in LEAGUES if code and name in TOURNAMENTS} | {
    code for q in TOURNAMENTS.values() for code in (q.values() if isinstance(q, dict) else [q]) if code} | {"worldcup"}

_AT = re.compile(r"^(?P<a>.+?)\s+(?P<sep>at|@)\s+(?P<b>.+)$", re.I)
_VS = re.compile(r"^(?P<a>.+?)\s+(?P<sep>vs\.?|v\.?|versus)\s+(?P<b>.+)$", re.I)
_TRAILING = re.compile(r"\s*(?:\([^)]*\)|\[[^\]]*\]|[-–,:]\s*(?:(?:game|week|round|match|leg)\b|test\s+\d).*)$", re.I)
_CRICKET_DAY = re.compile(r"\s*[-–,:]\s*day\s+\d.*$", re.I)  # "New Zealand - Day 5"; a fishing event keeps its day
# "England - 5th T20", "India, 1st Test: Best Batting", "NZ 2nd Test": which match, not the team.
_MATCH_NUMBER = re.compile(r"\s*[-–,:]?\s*\b\d+(?:st|nd|rd|th)\s+(?:T20I?|ODI|Test|game|match|leg|round|(?:semi|quarter)[- ]?final)\b.*$", re.I)
# "Man Utd 2009/10", "Spurs 2007", "QPR '12": the season of an old game. ("Schalke 04" stays.)
_SEASON_TAIL = re.compile(r"(?:\s+(?:(?:19|20)?\d{2}/(?:19|20)?\d{2}|(?:19|20)\d{2})|\s*'\d{2})$")
# "Chelsea/Man Utd 1999": home team first, as with "v". Only taken when both sides are known
# teams, since a slash is also part of names ("Bodø/Glimt") and seasons ("15/16").
_SLASH = re.compile(r"^(?P<a>[^/]+?)\s*/\s*(?P<b>[^/]+)$")
# "Live 3rd ODI SA" (from "Live 3rd ODI SA V BAN"): a lead-in with no separator after it.
_LEADING_LIVE = re.compile(r"^(?:live\b:?\s*)?(?:\d+(?:st|nd|rd|th)\s+(?:T20I?|ODI|Test)\s+)?", re.I)
# Words that make a side of "A at B" an event or a venue, not a team: "WPT World Championship at
# Wynn Las Vegas". The parser tries the part after a lead-in first, so "SEC Championship: Texas vs.
# Georgia" still splits as before.
_NOT_A_TEAM = re.compile(
    r"\b(?:championships?|tournament|invitational|main event|grand prix|open|poker|casino|resort|"
    r"hotel|speedway|raceway|country club|golf links|MND)\b", re.I)  # "Lewis Moody v MND": his illness
# What a listing says about the game around its matchup: "Sun Belt Championship: Louisiana Tech at
# Georgia Southern", "New Zealand v India, 2nd Test". Lead-ins that only name the league or show
# ("NFL Football", "EFL 26/27", "TSN Raptors in 30") say none of these words.
_EVENT_WORDS = re.compile(
    r"\b(?:championships?|bowl|cup|finals?|semi-?finals?|quarter-?finals?|round|leg|game\s+\d+|play-?offs?|"
    r"tournament|classic|invitational|showcase|challenge|shootout|series|wild ?card|divisional|derby|rivalry|"
    r"all-?star|tip-?off|regionals?|knockouts?|group stage|group\s+[a-l]|last\s+(?:4|8|16|32|64)|"
    r"\d+(?:st|nd|rd|th)\s+(?:test|odi|t20i?|match)|"
    r"only test|test\s+\d)\b", re.I)
# Which broadcast it is: "Prime Vision Alt Cast", "SkyCast", "ManningCast", "(Spanish)".
_BROADCAST_PAT = (
    r"\b(?:alt(?:ernate)?(?:[- ]?cast| broadcast| telecast| feed| presentation)|"
    r"(?!(?:broad|tele|pod|fore|news|out|type|simul)cast\b)\w+cast|mega-?cast|simulcast|prime vision|"
    r"command center|field pass|film room|sky ?cam|all-22|hometown radio|watch party|en espa[nñ]ol|"
    r"mnf playbook|playbook with next gen stats|(?:with )?peyton (?:and|&) eli|kay-?rod cast|funday football|"
    r"dunk the halls|multi-?view|radio (?:commentary|broadcast)|in asl|american sign language)\b"
    r"|^(?:spanish|español)$"
    r"|^(?!live )[\w'’&. -]+ broadcast$")  # whose: "Rangers Broadcast", "National Broadcast"
# A title that names one: "Live: Radio Commentary" over "Premier League: ...". "The Film Room" is a show.
_FILM_ROOM = re.compile(r"\bfilm room\b", re.I)
_BROADCAST = re.compile(_BROADCAST_PAT, re.I)
_BROADCAST_TAIL = re.compile(r"\s+[-–|]\s+(?=[^-–|]*(?:" + _BROADCAST_PAT.split("|^")[0] + r"))[^-–|]*$", re.I)
_LEADING_RANK = re.compile(r"^(?:No\.\s*\d+\s+|#\d+\s+|\(\d+\)\s*)", re.I)
# Show words around a matchup: "NFL Chiefs @ Bills Highlights", "Adesanya vs. Magomedov - Prelims".
_LEADING_LEAGUE = re.compile(r"^(?:NFL|NBA|WNBA|NHL|MLB|MLS|NCAA[FMBW]?|UFC|PFL|EPL|UCL)\s+", re.I)
_SHOW_WORDS = re.compile(
    r"\s*[-–:]?\s*\b(?:highlights|hlts|early prelims|prelims|main card|replay|recap|review|preview|"
    r"pre-?game|post-?game|rewind|full game)\b.*$",
    re.I,
)
# Which round it is, run into the first team in Australian listings: "Round 7 Port Adelaide vs Geelong",
# "RND2 MEL v GWS", "2014 R21 CAR v GEE", "1994 GF West Coast v Geelong". Only for these leagues and
# sports: elsewhere "SF" is San Francisco.
_ROUND_LEAD = re.compile(
    r"^(?:(?:19|20)\d\d\s+)?(?:(?:round|rnd|r)\s?(?P<round>\d{1,2})|"
    r"(?P<final>(?:grand|semi|preliminary|qualifying|elimination|quarter)[- ]?finals?(?:\s+\d)?)|"
    r"(?P<short>(?-i:GF|QF|PF|SF|EF)))\b\s*[-–:]?\s*(?=\S)", re.I)
_FINALS = {"GF": "Grand Final", "QF": "Qualifying Final", "PF": "Preliminary Final", "SF": "Semi Final",
           "EF": "Elimination Final"}
_ROUND_LEAD_LEAGUES = {"AFL", "AFLW", "NRL", "NRLW", "State of Origin", "NBL", "WNBL", "Super Netball"}
_ROUND_LEAD_SPORTS = {"Australian Rules Football", "Rugby League", "Netball"}
# "STK v WC": the AFL's clubs, as its broadcaster shortens them.
_AFL_SHORT = {
    **dict.fromkeys(("ADE", "ADEL"), "Adelaide"), **dict.fromkeys(("BL", "BRI", "BRIS"), "Brisbane"),
    **dict.fromkeys(("CAR", "CARL"), "Carlton"), **dict.fromkeys(("COL", "COLL"), "Collingwood"),
    "ESS": "Essendon", **dict.fromkeys(("FRE", "FREO"), "Fremantle"),
    **dict.fromkeys(("GC", "GCS", "GCFC"), "Gold Coast"), **dict.fromkeys(("GEE", "GEEL"), "Geelong"),
    "GWS": "GWS Giants", "HAW": "Hawthorn", **dict.fromkeys(("MEL", "MELB"), "Melbourne"),
    **dict.fromkeys(("NM", "NTH", "NMFC"), "North Melbourne"), **dict.fromkeys(("PA", "PORT"), "Port Adelaide"),
    **dict.fromkeys(("RIC", "RICH"), "Richmond"), "STK": "St Kilda", "SYD": "Sydney", "WB": "Western Bulldogs",
    **dict.fromkeys(("WC", "WCE"), "West Coast"),
}
# Melbourne United's short name. Only in Australia's basketball: anywhere else "M United" could be
# Manchester, so it stays as the listing has it.
_NBL_SHORT = {"M United": "Melbourne United", "M. United": "Melbourne United"}
# Tennis listings run the tournament and round into the first player: "Madrid SF 1 Alcaraz v
# Vacherot", "Rome Final Sinner v Ruud", "Day 1 Group Stage CRO v. KAZ".
_TENNIS_ROUND = re.compile(
    r"^(?P<place>(?:.*\s)?)(?:(?P<short>(?-i:SF|QF)s?)(?:\s?(?P<n>\d))?|"
    r"(?P<round>(?:(?:semi|quarter)[- ]?)?finals?(?:\s\d)?|group stage|(?-i:Group [A-H])|round of \d+|round \d|"
    r"(?:first|second|third|fourth|[1-4](?:st|nd|rd|th)) round))\s+(?P<player>(?!vs?\b)[^\W\d_].*)$", re.I)
_TENNIS_VS = re.compile(r"\s+vs?\.?\s+", re.I)
# After the second player: which match of the tie ("SUI Match 1 'Iga Swiatek; Belinda Bencic'") or
# where it was played ("Nadal at Miami"), kept as the event; and in the United Cup, which part of
# the day's coverage ("GBR - 7"), which says nothing.
_TENNIS_TAIL = re.compile(r"\s+(?P<match>Match \d)\b.*$|\s+at\s+(?P<place>\S.*)$", re.I)
_TENNIS_PART = re.compile(r"\s+-\s+\d{1,2}$")
_PLACEHOLDER_TEAM = re.compile(r"^(?:TBA|TBD|TBC|to be (?:announced|determined|confirmed))$", re.I)
_REMATCH = re.compile(r"\s+\d$")  # "Volkanovski vs. Holloway 3"
_COMBAT = {"ufc", "pfl", "boxing"}
# "... at 8:15 PM EST", "... on 2026-12-03": when the game is, not part of a team name.
_AT_TIME = re.compile(r"\s+(?:at|@)\s+\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?(?:\s+[A-Z]{2,4})?\s*$", re.I)
_BRACKETED_DATE = re.compile(r"\s*\(\d{4}-\d{2}-\d{2}(?:[ T][\d:]+)?\)\s*$")  # "Sharks vs. Flames (Sharks Broadcast) (2026-12-29 19:30:05)"
_ON_DATE = re.compile(r"\s+on\s+(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|\w{3,9},?\s+\w{3,9}\.?\s+\d{1,2})\s*$", re.I)
_LOOKS_LIKE_WHEN = re.compile(r"\d{1,2}:\d{2}|\d{4}-\d{2}-\d{2}|\b\d{1,2}\s*[ap]\.?m\b", re.I)


@dataclass
class SportsInfo:
    league: str | None = None
    league_name: str | None = None
    home_team: str | None = None
    away_team: str | None = None
    league_from_teams: bool = False  # the listing didn't say; both teams play in it
    league_from_show: bool = False  # the listing didn't say; its show's other listings did
    league_added: bool = False  # one of the user's own (set_added_leagues)
    separator: str | None = None  # how the listing put the teams: "at" (away first), "v" or "vs." (home first)
    sport: str | None = None  # "Football", "Soccer", "Tennis"...
    event_note: str | None = None  # what the game is, as the listing says: "Sun Belt Championship", "2nd Test"
    broadcast_note: str | None = None  # which broadcast it is: "Prime Vision Alt Cast", "SkyCast"
    # What the game is by the title, when the teams are in the subtitle ("2026 MLS Cup" over "New
    # England Revolution at Vancouver Whitecaps FC"): {event_note} when nothing else says.
    title_note: str | None = None
    tournament: str | None = None  # a tournament's name and year, for {league_title}: "2026 CONCACAF W Championship"

    def matchup(self, style: str = "listing", naming: str = "viewer") -> str | None:
        """The two teams as one phrase. "listing": in the listing's order and word ("Lakers at
        Celtics", "Arsenal v Chelsea", "UConn vs. Illinois"); "sport": home first with "v" for
        soccer, rugby and cricket, else "Away at Home". With sports named where the league plays
        (`naming` "league"), a league of the US or Canada goes the American way: "LAFC at Galaxy"."""
        if not (self.home_team and self.away_team):
            return None
        home_first = self.home_named_first(style, naming)
        if style == "sport":
            return f"{self.home_team} v {self.away_team}" if home_first else f"{self.away_team} at {self.home_team}"
        if not home_first:
            return f"{self.away_team} at {self.home_team}"
        return f"{self.home_team} {self.separator} {self.away_team}"

    def home_named_first(self, style: str = "listing", naming: str = "viewer") -> bool:
        """Whether `matchup` names the home team first, so artwork can show the teams in the same
        order: "Texas vs. Georgia" has Texas (home) on the left, "Drake at Michigan State" Drake."""
        if style == "sport":
            return (self.sport in HOME_FIRST_SPORTS or self.league_name in HOME_FIRST_LEAGUES) and not (
                naming == "league" and self.league in NORTH_AMERICAN_LEAGUES)
        return self.separator not in (None, "at")

    def sport_name(self, naming: str = "viewer") -> str | None:
        """The sport, named "viewer": as said where you watch (US: "Soccer"), or "league": as said
        where the league plays. Only soccer differs: "Football" for a league outside the US and
        Canada, and for competitions with no one home country (Champions League, World Cup,
        internationals), as UEFA and FIFA say. With no league known it stays "Soccer"."""
        if naming == "league" and self.sport == "Soccer" and (self.league or self.league_name) \
                and self.league not in NORTH_AMERICAN_LEAGUES:
            return "Football"
        return self.sport

    def sport_to_add(self, naming: str = "viewer") -> str | None:
        """The sport {league_title} says after the league's name. None when it never does: the name
        already says it ("Boxing"), college games ("College Football" is the name), a fight
        promotion ("UFC"), a tournament, or a league the user added."""
        name, sport = self.league_name, self.sport_name(naming)
        if not name or not sport or self.tournament or self.league_added or (self.league or "").startswith("ncaa") \
                or self.league in _COMBAT or name in _NAME_ONLY or name in _NO_LEAGUE_TITLE \
                or sport.lower() in name.lower():
            return None
        return sport

    @property
    def league_title(self) -> str | None:
        return self.league_title_name()

    def league_title_name(self, naming: str = "viewer") -> str | None:
        """The league and sport as US guides title games: "College Football", "Women's College
        Basketball", "NFL Football", "English Premier League Soccer" (or "… Football", named
        where the league plays). A league whose name already says the sport ("Boxing") or a
        fight promotion ("UFC") is just its name, a tournament its name and year ("2026 FIFA World
        Cup"); no league, nothing."""
        if self.tournament:
            return self.tournament
        if self.league_added:
            return self.league_name  # exactly as the user typed it
        name, sport = self.league_name, self.sport_name(naming)
        if not name or name in _NO_LEAGUE_TITLE:
            return None
        if (self.league or "").startswith("ncaa") and sport:
            women = "Women's " if "Women's" in name else ""  # men's events don't say so
            return f"{women}College {sport}"
        name = name.removesuffix(" Tour")  # "ATP Tour" -> "ATP Tennis"
        return with_sport(name, self.sport_to_add(naming))

    def as_vars(self, matchup_style: str = "listing", sport_naming: str = "viewer") -> dict:
        return {
            "league": self.league, "league_name": self.league_name, "sport": self.sport_name(sport_naming),
            "league_title": self.league_title_name(sport_naming),
            "home_team": self.home_team, "away_team": self.away_team,
            "matchup": self.matchup(matchup_style, sport_naming),
            "event_note": self.event_note, "broadcast_note": self.broadcast_note,
        }


def with_sport(name: str, sport: str | None) -> str:
    """"NFL" -> "NFL Football"; a name that says the sport stays as it is."""
    if not sport or sport.lower() in name.lower():
        return name
    base, paren, note = name.partition(" (")
    return f"{base} {sport} ({note}" if paren else f"{name} {sport}"  # "The Hundred Cricket (Women's)"


def known_league(name: str) -> SportsInfo | None:
    """A built-in league by its name or a title that says it ("NFL", "College Football"), as a
    listing of it would be read. A tournament gets this year."""
    year = str(datetime.date.today().year)
    found = next(((c, n) for c, n, _ in LEAGUES if n.casefold() == name.casefold()), None)
    if not found:
        title = name if _YEAR.search(name) else f"{year} {name}"
        info = parse_sports(title, None, ["Sports"])
        return info if info.league_name else None
    code, own = found
    info = SportsInfo(league=code or None, league_name=own, sport=sport_of(code, own, [own]))
    if own in TOURNAMENTS:
        info.tournament = f"{own} {year}" if own in _YEAR_AFTER else f"{year} {own}"
    return info


def _clean_team(name: str) -> str:
    name = _SHOW_WORDS.sub("", name.strip())
    name = _BROADCAST_TAIL.sub("", name)  # "Giants - ManningCast"
    name = _LEADING_LIVE.sub("", name)
    name = _MATCH_NUMBER.sub("", name)
    name = _TRAILING.sub("", name)
    name = _SEASON_TAIL.sub("", name)
    name = _LEADING_RANK.sub("", name)
    name = _LEADING_LEAGUE.sub("", name)
    return name.strip(" -–:,.")


def _plausible_team(name: str) -> bool:
    return (
        len(name) <= 60
        and not _LOOKS_LIKE_WHEN.search(name)
        and not _PLACEHOLDER_TEAM.match(name)
        and not _NOT_A_TEAM.search(name)
        and not name[:1].islower()  # "Plays at the Plate" is not a game
    )


def _strip_when(text: str) -> str:
    text = _BRACKETED_DATE.sub("", text)
    for rx in (_AT_TIME, _ON_DATE, _AT_TIME):
        text = rx.sub("", text)
    return text


def _split_slash(text: str) -> tuple[str, str] | None:
    """Returns (away, home) for "Home/Away"."""
    m = _SLASH.match(_strip_when(text.strip()))
    return (_clean_team(m["b"]), _clean_team(m["a"])) if m else None


def _split_matchup(text: str) -> tuple[str, str] | None:
    """Returns (away, home)."""
    text = _strip_when(text.strip())
    m = _AT.match(text)
    if m:
        return _clean_team(m["a"]), _clean_team(m["b"])
    m = _VS.match(text)
    if m:
        return _clean_team(m["b"]), _clean_team(m["a"])
    return None


# The user's own leagues (Rules page), looked for after the ones above: (code, name, pattern). The
# code is always empty: no art, no ESPN.
_added: list[tuple[str, str, re.Pattern]] = []
_added_from: tuple = ()
_added_version = 0


def set_added_leagues(leagues: tuple[tuple[str, tuple[str, ...]], ...]) -> None:
    """Use these leagues too: (name, the words or phrases that mean it)."""
    global _added, _added_from, _added_version
    if leagues == _added_from:
        return
    _added = [("", name, re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(words, key=len, reverse=True)))
                                    + r")(?!\w)", re.I)) for name, words in leagues]
    _added_from = leagues
    _added_version += 1


def _find_league(*texts: str | None) -> tuple[str, str, re.Pattern] | None:
    return _search_leagues(_added_version, " | ".join(t for t in texts if t))


class Remembered:
    """Answers kept for the same questions later, in two halves: when the newer one is full, only the
    older one is forgotten. Forgetting everything would make each pass over a guide with more
    listings than it holds work them all out again."""

    def __init__(self, half: int):
        self.least = self.half = half
        self.clear()

    def clear(self) -> None:
        self.new, self.old = {}, {}

    def __len__(self) -> int:
        return len(self.new) + len(self.old)

    def get(self, key):
        found = self.new.get(key)
        if found is None and (found := self.old.get(key)) is not None:
            self.put(key, found)  # still in use
        return found

    def put(self, key, value) -> None:
        if len(self.new) >= self.half:
            self.new, self.old = {}, self.new
        self.new[key] = value


def make_room(listings: int) -> None:
    """Remember enough for a guide this size, which a build goes through several times. Not more:
    the app runs for months, and what's remembered of old guides only takes up memory."""
    for kept in (_parsed, _leagues_found):
        kept.half = max(kept.least, listings)


_leagues_found = Remembered(1 << 15)  # ~200 patterns per search, for the same titles again and again
_NONE_FOUND = object()


def _search_leagues(version: int, blob: str) -> tuple[str, str, re.Pattern] | None:
    found = _leagues_found.get((version, blob))
    if found is None:
        found = _LEAGUE_FINDER.first(blob) or next((league for league in _added if league[2].search(blob)), _NONE_FOUND)
        _leagues_found.put((version, blob), found)
    return None if found is _NONE_FOUND else found


_LEAGUE_NAMES: dict[str, str] = {}
for _code, _name, _ in LEAGUES:
    _LEAGUE_NAMES.setdefault(_code, _name)
_LEAGUE_NAMES.update({"cfl": "CFL", "aus.1": "A-League"})

# The sport of each league the team index covers (soccer unless listed).
_SPORT = {"nfl": "football", "cfl": "football", "ufl": "football", "nba": "basketball", "wnba": "basketball",
          "nhl": "hockey", "mlb": "baseball", "nbl": "basketball", "afl": "aussie rules"}
# Sports a category names: a "Rugby" or "Cricket" listing is no NBA game, whatever its teams are called.
_CATEGORY_SPORTS = [
    (re.compile(r"american football|gridiron", re.I), {"football"}),
    (re.compile(r"australian rules", re.I), {"aussie rules"}),
    (re.compile(r"(?<!australian rules )\bfootball\b", re.I), {"football", "soccer", "aussie rules"}),
    (re.compile(r"\bsoccer\b", re.I), {"soccer"}),
    (re.compile(r"\bhockey\b", re.I), {"hockey"}),
    (re.compile(r"\bbasketball\b", re.I), {"basketball"}),
    (re.compile(r"\b(?:baseball|softball)\b", re.I), {"baseball"}),
    (re.compile(r"\b(?:rugby|cricket|lacrosse|volleyball|tennis|golf|boxing|mma|wrestling|racing|motorsports|"
                r"darts|snooker|cycling|athletics)\b", re.I), {"other"}),
]


# Categories of listings that aren't games, whatever their subtitle says.
_NOT_SPORT = re.compile(r"movie|film|drama|comedy|sitcom|musical|music|animat|anime|children|kids|news|soap|"
                        r"reality|game show|talk show|cooking|travel|religio", re.I)


def category_sports(categories: list[str] | None) -> set[str]:
    """The sports a listing's categories name ("Basketball" -> {"basketball"}); empty if none."""
    cats = [c.lower() for c in categories or []]
    return set().union(*(sports for c in cats for rx, sports in _CATEGORY_SPORTS if rx.search(c)))


def infer_league(away: str, home: str, categories: list[str] | None) -> str | None:
    """The league both teams play in, when the listing doesn't say: the one league that has both,
    never a league of another sport than the categories name. Nicknames ("Giants at Angels") only
    count in a sports listing; otherwise both teams must be named in full ("Boston Bruins vs.
    Florida Panthers"), and the categories must not make it something else ("Jets vs. Sharks" may
    be West Side Story)."""
    cats = [c.lower() for c in categories or []]
    if not any(c in SPORTS_CATEGORIES for c in cats):
        if any(_NOT_SPORT.search(c) for c in cats):
            return None
        if not (teamindex.is_full_name(away) and teamindex.is_full_name(home)):
            return None
    common = set(teamindex.leagues_for(away) & teamindex.leagues_for(home))
    named = category_sports(cats)
    if named:
        common = {code for code in common if _SPORT.get(code, "soccer") in named}
    return common.pop() if len(common) == 1 else None


def detect_league(*texts: str | None) -> tuple[str, str] | None:
    found = _find_league(*texts)
    return found[:2] if found else None


def _strip_league(team: str, rx: re.Pattern | None) -> str:
    """"FA Cup Barrow" (from "Live FA Cup Barrow v Kidderminster") -> "Barrow"."""
    m = rx.match(team) if rx else None
    return team[m.end():].strip(" -–:,.") if m and m.end() < len(team) else team


# parse_sports' answers, while the leagues learned from shows and the team index stay the same:
# a build asks about each listing several times (sorting, notes, replays, college games...).
_parsed = Remembered(50_000)
_parsed_for: tuple[int, ...] = ()


def parse_sports(title: str | None, sub_title: str | None, categories: list[str] | None = None,
                 league_code: str | None = None, hints: bool = True) -> SportsInfo:
    """`league_code`: the league ESPN found these teams playing in at the listing's time (college
    games whose listing doesn't say). `hints`: use the leagues learned from the show's other listings.
    Each call gets its own copy, which the caller may change."""
    global _parsed_for
    state = (_show_leagues_version, _added_version, teamindex.version())
    if state != _parsed_for:
        _parsed.clear()
        _parsed_for = state
    try:
        key = (title, sub_title, tuple(categories) if categories else None, league_code, hints)
        info = _parsed.get(key)
    except TypeError:  # something unhashable: just work it out
        return _parse_sports(title, sub_title, categories, league_code, hints)
    if info is None:
        info = _parse_sports(title, sub_title, categories, league_code, hints)
        if state == (_show_leagues_version, _added_version, teamindex.version()):  # unless the index loaded meanwhile
            _parsed.put(key, info)
    return dataclasses.replace(info)


def _parse_sports(title: str | None, sub_title: str | None, categories: list[str] | None,
                  league_code: str | None, hints: bool) -> SportsInfo:
    info = SportsInfo()
    league = _find_league(title, sub_title, *(categories or []))
    if league:
        info.league, info.league_name = league[:2]
        info.league_added = league in _added
        if not info.league_added and info.league_name in TOURNAMENTS:
            _tournament(info, league[2], title, sub_title)

    # (text that may be the matchup, the lead-in before it, whether it's the subtitle's)
    candidates: list[tuple[str, str, bool]] = []
    # Its sport by the words of its categories and titles, worked out once, and only when needed.
    words = functools.cache(lambda: _sport_in_words(categories, title, sub_title))
    said = (_sport_of_league(*league[:2]) if league else None) or words()
    tennis = said == "Tennis"
    tennis_notes: dict[bool, str] = {}
    for text in (sub_title, title):
        if not text:
            continue
        in_sub = text is sub_title
        text = _strip_when(text.strip())
        if tennis and (m := _TENNIS_VS.search(text)):
            if league and league[1] == "United Cup":
                text = _TENNIS_PART.sub("", text)
            if tail := _TENNIS_TAIL.search(text, m.end()):
                text, tennis_notes[in_sub] = text[:tail.start()], tail["match"] or tail["place"]
        text = re.sub(r"(?<=\S):(?=[^\s\d/])", ": ", text)  # "EFL 15/16:AFC Wimbledon v Plymouth"
        head, semi, _ = text.partition("; ")
        if semi and _split_matchup(head):
            text = head  # "Mumbai City FC vs Inter Kashi; Indian Super League Highlights"
        # "SEC Championship: Texas vs. Georgia", "College Football - North Texas at UTSA":
        # try the part after a lead-in first, so the lead-in doesn't end up in a team name.
        for sep in (": ", " - ", " – ", " | "):
            if sep in text:
                lead, rest = text.rsplit(sep, 1)
                candidates.append((rest, lead, in_sub))
        candidates.append((text, "", in_sub))
    if (league and league[1] in _ROUND_LEAD_LEAGUES) or said in _ROUND_LEAD_SPORTS:
        candidates = [_round_lead(*c, league[2] if league else None) for c in candidates]
    elif tennis:
        candidates = [t for c in candidates if (t := _tennis(*c, league, title))]

    def found(split, known_only=False):
        for text, lead, in_sub in candidates:
            teams = split(text)
            if teams:
                teams = tuple(_strip_league(t, league[2] if league else None) for t in teams)
            if teams and all(teams) and all(_plausible_team(t) for t in teams):
                if not known_only or all(teamindex.leagues_for(t) for t in teams):
                    return teams, _separator(text), text, lead, in_sub
        return None

    teams = None
    if hit := found(_split_matchup) or found(_split_slash, known_only=True):
        teams, info.separator, text, lead, in_sub = hit
        info.event_note, info.broadcast_note = _notes(lead, _tail(text))
        if in_sub in tennis_notes:
            info.event_note = " - ".join(x for x in (info.event_note, tennis_notes[in_sub]) if x)
        if in_sub and title and not info.event_note:
            info.title_note = _title_note(title)  # "2026 MLS Cup" over the teams
        if in_sub and title and not info.broadcast_note and not _FILM_ROOM.search(title):
            info.broadcast_note = _notes(title, "")[1]
    elif sub_title and info.league:
        # A league's game with the teams not listed yet: "Saudi Super Cup Soccer" over "Final".
        info.event_note, info.broadcast_note = _notes(sub_title, "")
    if teams:
        sport = _sport_of_league(info.league, info.league_name) or words()
        if info.league in _COMBAT:
            teams = tuple(_REMATCH.sub("", t) for t in teams)
        if info.league_name == "Cricket":  # "SA V BAN"
            teams = tuple(_CRICKET_DAY.sub("", t) for t in teams)
            teams = tuple(countries.CRICKET_SHORT.get(t, t) if t.isupper() else t for t in teams)
        elif info.league_name in ("AFL", "AFLW") or sport == "Australian Rules Football":
            teams = tuple(_AFL_SHORT.get(t, t) for t in teams)
        elif sport == "Basketball":
            teams = tuple(_NBL_SHORT.get(t, t) for t in teams)
        info.away_team, info.home_team = teams
        if info.league is None and league_code:
            info.league, info.league_name = league_code, _LEAGUE_NAMES.get(league_code, league_code)
            info.league_from_teams = True
        if info.league is None:
            code = infer_league(*teams, categories)
            if code:
                info.league, info.league_name = code, _LEAGUE_NAMES.get(code, code)
                info.league_from_teams = True
        if info.league is None and hints:
            code = _show_leagues.get(show_key(title, sub_title) or "")
            if code and _fits_show_league(code, *teams, categories):
                info.league, info.league_name = code, _LEAGUE_NAMES.get(code, code)
                info.league_from_show = True
        if info.league == "" and info.league_name == "EFL":
            info.league = _efl_division(*teams)
            if info.league != "epl":
                info.league_name = _LEAGUE_NAMES[info.league]
        # National teams by their country's name ("Jamaica"), as the flags and other listings have them.
        if info.tournament and all(countries.country(t) for t in teams):
            info.away_team, info.home_team = (countries.country(t) for t in teams)
        # An international game of a sport game-thumbs has no league for: flags.
        if not info.league and all(countries.country(t) for t in teams):
            info.away_team, info.home_team = (countries.country(t) for t in teams)
            info.league, info.league_name = "country", info.league_name or "International"
        elif not info.league and info.tournament and all(countries.country(countries.senior(t)) for t in teams):
            info.league = "country"  # "Canada U20": Canada's flag, under the name the listing gives
    info.sport = _sport_of_league(info.league, info.league_name) or words()
    return info


def _round_lead(text: str, lead: str, in_sub: bool, rx: re.Pattern | None) -> tuple[str, str, bool]:
    """A candidate matchup with the round before its first team moved to the lead-in: "AFL - Round 7
    Geelong v Carlton" -> "Geelong v Carlton" after "Round 7"."""
    rest = _strip_league(text, rx)
    m = _ROUND_LEAD.match(rest)
    if not m:
        return text, lead, in_sub
    note = f"Round {m['round']}" if m["round"] else m["final"] or _FINALS[m["short"]]
    return rest[m.end():], f"{lead} - {note}" if lead else note, in_sub


def _tennis(text: str, lead: str, in_sub: bool, league: tuple | None, title: str | None) -> tuple[str, str, bool] | None:
    """A candidate tennis match with the round before its first player moved to the lead-in: "Rome
    Final Sinner v Ruud" -> "Sinner v Ruud" after "Rome Final". None when it isn't one match: two
    of them ("Halle SFs Zverev v Fritz / Tiafoe v Altmaier")."""
    sides = _TENNIS_VS.split(text)
    if len(sides) > 2:
        return None
    m = _TENNIS_ROUND.match(_strip_league(sides[0], league[2] if league else None)) if len(sides) == 2 else None
    if not m:
        return text, lead, in_sub
    if m["short"]:
        note = ("Semi-Final" if m["short"][0] == "S" else "Quarter-Final") + (f" {m['n']}" if m["n"] else "")
    else:
        note = m["round"]
    note = (m["place"] + note).strip(" -–:,")
    if in_sub and title and not lead and league and league[1] not in _SPORT_OF_NAME:
        lead = _title_note(title) or ""  # "ATP Finals" over "Singles Final Zverev v Alcaraz"
    return text[len(sides[0]) - len(m["player"]):], f"{lead} - {note}" if lead else note, in_sub


def _tournament(info: SportsInfo, rx: re.Pattern, title: str | None, sub_title: str | None) -> None:
    """A tournament's name for {league_title}: ours, with the year the listing gives where the
    tournament puts it ("2026 FIFA World Cup", "UEFA Euro 2028"), and "Qualifying" for its
    qualifiers, which have a league of their own ("fifa.worldq.concacaf")."""
    texts = [t for t in (title, sub_title) if t]
    both = " | ".join(texts)
    named = next((t for t in texts if rx.search(t)), both)  # the year of the text naming it, else either's
    year = (_YEAR.search(named) or _YEAR.search(both) or [None])[0]
    name = info.league_name
    label = (f"{name} {year}" if name in _YEAR_AFTER else f"{year} {name}") if year else name
    if _QUALIFYING.search(both):
        qual = TOURNAMENTS[name]
        if isinstance(qual, dict):
            conf = _CONFEDERATION.search(both)
            qual = qual.get(conf[1].lower(), "") if conf else ""
        info.league, info.league_name = qual, f"{name} Qualifying"
        label += " Qualifying"
    info.tournament = label


def _tail(text: str) -> str:
    """What follows the second team in a matchup and isn't part of its name: ", 2nd Test",
    " - ManningCast", " (Spanish)"."""
    m = _AT.match(_strip_when(text.strip())) or _VS.match(_strip_when(text.strip()))
    if not m:
        return ""
    raw = m["b"].strip()
    team = _clean_team(raw)
    at = raw.find(team) if team else -1
    return raw[at + len(team):] if at >= 0 else ""


def _is_event(part: str) -> bool:
    """Whether a lead-in or tail names the game ("Big Ten Championship", "Round of 16", "2nd Test")
    rather than only its league ("United Rugby Championship", "FA Cup") or show."""
    if not _EVENT_WORDS.search(part):
        return False
    rest = part
    for _, _, rx in (*_LEAGUE_RES, *_added) if _LEAGUE_FINDER.first(part) else _added:
        rest = rx.sub("", rest)
    return bool(_EVENT_WORDS.search(rest))


# Words that belong to a broadcast's name, not the game's: "Field Pass with The Pat McAfee Show".
_FEED_WORDS = re.compile(r"\b(?:with|show)\b", re.I)


def _event_words(words: list[str], from_end: bool) -> int:
    """How many words at the end (or start) of `words` name the game: the most that do without
    taking a broadcast's own words ("with ...", "... Show"); 0 when none do."""
    for n in range(len(words), 0, -1):
        part = " ".join(words[-n:] if from_end else words[:n])
        if _is_event(part) and not _BROADCAST.search(part) and not _FEED_WORDS.search(part):
            return n
    return 0


# A sport's name after a title's note: "Italian Super Cup Soccer", "ONE Championship Mixed Martial Arts".
_TITLE_SPORT = re.compile(
    r"\s+(?:soccer|football|basketball|baseball|hockey|ice hockey|softball|volleyball|lacrosse|rugby(?: union| league)?|"
    r"cricket|tennis|golf|boxing|mma|mixed martial arts|wrestling)$", re.I)
# Fight promotions and other organisations whose names say "championship": not what the game is.
_NOT_A_NOTE = re.compile(r"^(?:ONE Championship|ONE Friday Fights|Ultimate Fighting Championship)$", re.I)


def _title_note(title: str) -> str | None:
    """What the game is by the title, for a listing with the teams in its subtitle: "2026 MLS Cup".
    Not a league's or show's name ("MLS Soccer", "College Football"), a fight promotion's ("ONE
    Championship Mixed Martial Arts"), or a sport."""
    note = _notes(title, "")[0]
    if not note:
        return None
    note = _TITLE_SPORT.sub("", note).strip()
    if not note or _NOT_A_NOTE.match(note) or not _is_event(note):
        return None
    return note


def _split_broadcast(part: str) -> tuple[str, str | None]:
    """(broadcast, event) of a part naming both with no separator: "SkyCast+ CFP First Round" ->
    ("SkyCast+", "CFP First Round"), "Field Pass with The Pat McAfee Show CFP First Round" ->
    ("Field Pass with The Pat McAfee Show", "CFP First Round"), "CFP First Round ManningCast" the
    other way round. Only when the rest names the game: "Peyton and Eli ManningCast" stays whole."""
    m = _BROADCAST.search(part)
    end = m.end() + len(re.match(r"\+*", part[m.end():])[0])  # "SkyCast+"
    after, before = part[end:].split(), part[:m.start()].split()
    if n := _event_words(after, from_end=True):
        return " ".join(part.split()[:-n]).strip(" -–:|,"), " ".join(after[-n:]).strip(" -–:|,")
    if n := _event_words(before, from_end=False):
        return " ".join(part.split()[n:]).strip(" -–:|,"), " ".join(before[:n]).strip(" -–:|,")
    return part, None


def _notes(lead: str, tail: str) -> tuple[str | None, str | None]:
    """(event note, broadcast note) from the text before and after a matchup. "SkyCast - SEC
    Championship" gives both; "College Football - Pac-12 Championship" the second part."""
    text = " | ".join(x for x in (lead, re.sub(r"\(([^)]*)\)", r" | \1 | ", tail)) if x)
    events, broadcasts = [], []
    for part in re.split(r":\s+|\s+[-–|]\s+|^\s*[-–:|,]\s*", text):
        part = _SHOW_WORDS.sub("", part)  # "2nd Test Review"
        part = re.sub(r"^live\b:?\s*", "", part, flags=re.I).strip(" -–:|,.")  # "Live 1st Test"
        if not part:
            continue
        if _BROADCAST.search(part):
            broadcast, event = _split_broadcast(part)
            broadcasts.append(broadcast)
            if event:
                events.append(event)
        elif _is_event(part):
            events.append(part)
    return " - ".join(events) or None, " - ".join(broadcasts) or None


# Small words title case leaves lower: "Last 16", "The Battle of the Bay".
_MINOR_WORDS = {"a", "an", "and", "at", "by", "de", "for", "in", "of", "on", "or", "the", "to", "v", "vs", "vs."}
DESC_NOTE_WORDS = 8


def desc_note(desc: str | None) -> str | None:
    """The note a description gives as its first sentence ("Last 16.", "Second Round.", "The 113th
    Grey Cup Championship. From Nov. 15, 2026."), for games whose title and subtitle give none.
    Only a short sentence in title case that names the game counts: not "Local and regional
    news.", "From Lumen Field in Seattle." or "Highlights from the Big Ten Championship."."""
    if not desc:
        return None
    first = re.split(r"(?<=[a-z0-9)])[.!](?:\s+|$)", desc.strip(), maxsplit=1)[0].strip()
    first = re.sub(r"^the\s+", "", first, flags=re.I)
    words = first.split()
    if not words or len(words) > DESC_NOTE_WORDS or re.match(r"from\b", first, re.I) or _SHOW_WORDS.search(first):
        return None
    if any(w.lower() not in _MINOR_WORDS and re.search(r"[a-z]", w, re.I) and not re.match(r"[A-Z0-9]", w) for w in words):
        return None  # not title case: a sentence of prose
    if _BROADCAST.search(first) or not _is_event(first):
        return None
    return first


def _separator(text: str) -> str:
    """The word between the teams, tidied: "at" ("@" too), "v" or "vs." ("versus" too); a slash
    ("Chelsea/Man Utd", home first) is "v"."""
    text = _strip_when(text.strip())
    if _AT.match(text):
        return "at"
    m = _VS.match(text)
    if not m:
        return "v"
    return "v" if m["sep"].lower().rstrip(".") == "v" else "vs."


# ------------------------------------------------------------------ the sport

# The sport of each league, as US guides name it: the NFL's is "Football", the Premier League's
# "Soccer".
_LEAGUE_SPORTS = {
    "Football": "nfl ufl cfl ncaaf",
    "Basketball": "nba wnba nbag ncaam ncaaw nbl",
    "Baseball": "mlb milb ncaabb",
    "Softball": "ncaasbw",
    "Hockey": "nhl ahl pwhl iihf ncaah ncaawh",
    "Field Hockey": "ncaawfh",
    "Australian Rules Football": "afl",
    "Rugby League": "nrl",
    "Soccer": "mls ind.1 aus.1 aus.w.1 ksa.1 ksa.super_cup ita.super_cup esp.super_cup usa.nwsl epl uefa europa segunda copadelrey laliga ned.1 bundesliga seriea ligue1 "
              "fifa.wworld.u17 fifa.world.u17 fifa.world.u20 fifa.cwc fifa.wwc worldcup championship league-one "
              "league-two engleaguecup engfa scup slcup sch sl1 sl2 spfl ncaas ncaaws",
    "Rugby": "6n rwc urc prem",
    "Cricket": "the100w the100m ipl bbl psl sa20 cpl t20blast mlc",
    "MMA": "ufc pfl",
    "Boxing": "boxing",
    "Tennis": "atp wta",
    "Lacrosse": "nll ncaalax ncaawlax",
    "Volleyball": "ncaavb ncaawvb",
    "Water Polo": "ncaawp ncaawwp",
}
_SPORT_OF_LEAGUE = {code: sport for sport, codes in _LEAGUE_SPORTS.items() for code in codes.split()}
# Leagues the table has no code for (or "country", whose sport its name says).
_SPORT_OF_NAME = {
    "Poker": "Poker", "Cricket": "Cricket", "Premiership Women's Rugby": "Rugby",
    "Women's Six Nations": "Rugby", "Women's Rugby World Cup": "Rugby", "Rugby Nations Championship": "Rugby",
    "Rugby League World Cup": "Rugby League", "TGL": "Golf", "EFL": "Soccer", "FIFA Youth World Cup": "Soccer",
    "International Friendly": "Soccer", "Women's International Friendly": "Soccer",
    "Women's Big Bash League": "Cricket", "Women's Premier League": "Cricket", "Arena Football": "Football",
    "AFLW": "Australian Rules Football", "NRLW": "Rugby League", "State of Origin": "Rugby League",
    "WNBL": "Basketball", "Super Netball": "Netball", "Pro Kabaddi League": "Kabaddi", "I-League": "Soccer",
    "League One Volleyball": "Volleyball",
    "FIS Ski Jumping World Cup": "Ski Jumping", "IBU Biathlon World Cup": "Biathlon", "IBSF World Cup": "Bobsled",
    "FIL Luge World Cup": "Luge", "UCI Cyclo-Cross World Cup": "Cycling", "UCI Mountain Bike World Cup": "Cycling",
    "FEI Jumping World Cup": "Equestrian", "ISU Speed Skating World Cup": "Speed Skating",
    **{f"FIS {x} World Cup": "Skiing" for x in ("Cross-Country", "Freestyle Ski", "Alpine Ski", "Nordic Combined")},
    "FIS Snowboard World Cup": "Snowboarding",
    "United Cup": "Tennis", "IIHF World Junior Championship": "Hockey", "World Baseball Classic": "Baseball",
}
# Sports named in categories, or failing those in the title: the first that fits wins.
_SPORT_WORDS = [(re.compile(p, re.I), name) for p, name in [
    (r"\baustralian rules\b", "Australian Rules Football"),
    (r"\bamerican football\b|\bgridiron\b", "Football"),
    (r"\bsoccer\b", "Soccer"),
    (r"\bfootball\b", "Football"),
    (r"\bbasketball\b", "Basketball"),
    (r"\bsoftball\b", "Softball"),
    (r"\bbaseball\b", "Baseball"),
    (r"\bfield hockey\b", "Field Hockey"),
    (r"\bhockey\b", "Hockey"),
    (r"\blacrosse\b", "Lacrosse"),
    (r"\bbeach volleyball\b", "Beach Volleyball"),
    (r"\bvolleyball\b", "Volleyball"),
    (r"\bwater polo\b", "Water Polo"),
    (r"\brugby league\b", "Rugby League"),
    (r"\brugby\b", "Rugby"),
    (r"\bcricket\b", "Cricket"),
    (r"\bnetball\b", "Netball"),
    (r"\bkabaddi\b", "Kabaddi"),
    (r"\bpickleball\b", "Pickleball"),
    (r"\btennis\b", "Tennis"),
    (r"\bgolf\b", "Golf"),
    (r"\bmma\b|\bmixed martial arts\b", "MMA"),
    (r"\bboxing\b", "Boxing"),
    (r"\bwrestling\b", "Wrestling"),
    (r"\bhorse racing\b|\bthoroughbred\b|\bharness racing\b", "Horse Racing"),
    (r"\bauto racing\b|\bmotor ?sports?\b|\bnascar\b|\bformula (?:1|one)\b|\bindycar\b", "Auto Racing"),
    (r"\bmotorcycle racing\b|\bmotogp\b|\bsuperbike\b|\b(?:moto|super|arena|enduro)-?cross\b", "Motorcycle Racing"),
    (r"\bsno-?cross\b|\bsnowmobile\b", "Snowmobile Racing"),
    (r"\bcycling\b|\bcyclo-?cross\b|\bbicycle racing\b|\bmountain biking\b", "Cycling"),
    (r"\bdarts\b", "Darts"),
    (r"\bsnooker\b", "Snooker"),
    (r"\bbilliards\b|\bpool\b", "Billiards"),
    (r"\bbowling\b", "Bowling"),
    (r"\bfishing\b", "Fishing"),
    (r"\bswimming\b|\bdiving\b", "Swimming"),
    (r"\bgymnastics\b", "Gymnastics"),
    (r"\bathletics\b|\btrack and field\b|\bmarathon\b", "Track and Field"),
    (r"\bfigure skating\b", "Figure Skating"),
    (r"\bbiathlon\b", "Biathlon"),
    (r"\bbobsle(?:d|igh)\b", "Bobsled"),
    (r"\bskeleton\b", "Skeleton"),
    (r"\bluge\b", "Luge"),
    (r"\bski jumping\b", "Ski Jumping"),
    (r"\bskiing\b|\bsnowboard", "Skiing"),
    (r"\btriathlon\b", "Triathlon"),
    (r"\bstrongman\b", "Strongman"),
    (r"\bcrossfit\b|\brogue invitational\b", "CrossFit"),
    (r"\btimbersports\b", "Timbersports"),
    (r"\bcurling\b", "Curling"),
    (r"\bpoker\b", "Poker"),
    (r"\besports\b", "Esports"),
    (r"\brodeo\b|\bbull riding\b", "Rodeo"),
    (r"\bequestrian\b|\bshow jumping\b|\bFEI\b", "Equestrian"),
    (r"\bsurfing\b", "Surfing"),
    (r"\bsailing\b", "Sailing"),
]]


def sport_of(league: str | None, league_name: str | None, categories: list[str] | None,
             title: str | None = None, sub_title: str | None = None) -> str | None:
    """The sport: from the league ("nfl" -> "Football", "epl" -> "Soccer"), else the first sport
    the categories name, else one the title or subtitle names."""
    return _sport_of_league(league, league_name) or _sport_in_words(categories, title, sub_title)


def _sport_of_league(league: str | None, league_name: str | None) -> str | None:
    if league_name in _SPORT_OF_NAME:
        return _SPORT_OF_NAME[league_name]
    if league_name and league_name.removesuffix(" Qualifying") in TOURNAMENTS:
        return "Soccer"
    return _SPORT_OF_LEAGUE.get(league)


# Any of the words above: most titles have none, so they're ruled out with one search.
_ANY_SPORT_WORD = re.compile("|".join(rx.pattern for rx, _ in _SPORT_WORDS), re.I)


def _sport_named(text: str) -> str | None:
    if not _ANY_SPORT_WORD.search(text):
        return None
    return next((name for rx, name in _SPORT_WORDS if rx.search(text)), None)


_category_sport = functools.lru_cache(maxsize=4096)(_sport_named)  # the same few hundred again and again


def _sport_in_words(categories: list[str] | None, title: str | None, sub_title: str | None) -> str | None:
    for category in categories or []:
        if found := _category_sport(category):
            return found
    return _sport_named(" | ".join(x for x in (title, sub_title) if x))


HOME_FIRST_SPORTS = {"Soccer", "Rugby", "Rugby League", "Cricket", "Australian Rules Football", "Netball", "Kabaddi"}
HOME_FIRST_LEAGUES = {"NBL", "WNBL"}  # by name: Australia's basketball too
# Leagues of the US and Canada among the soccer and cricket ones: named where they play, it's
# still "Soccer", and their matchups go "Away at Home".
NORTH_AMERICAN_LEAGUES = {"mls", "usa.nwsl", "ncaas", "ncaaws", "mlc"}
SPORT_NAMINGS = ("viewer", "league")
# Leagues {league_title} gives by name alone: the sport would read oddly after them.
_NAME_ONLY = {"International Friendly", "Women's International Friendly", "AFL", "AFLW", "NRL", "NRLW"}
# And ones it leaves empty: "World Cup" is every other sport's ("Biathlon World Cup"), so the
# listing's own title says more.
_NO_LEAGUE_TITLE = {"World Cup", *(name for code, name, _ in LEAGUES if not code and name.endswith(" World Cup")
                                   and name.startswith(("FIS ", "IBU ", "IBSF ", "FIL ", "UCI ", "FEI ", "ISU ")))}


_ENGLISH = {"epl", "championship", "league-one", "league-two"}


def _efl_division(away: str, home: str) -> str:
    """The division of an "EFL" game, which the listing doesn't say: the one both teams play in
    now. Otherwise (a cup tie, an old game from before a promotion, a team the index doesn't
    know) the Premier League: game-thumbs looks for teams in its feeder leagues too, so both
    sides still get their crest, with the Premier League's in the middle."""
    common = set(teamindex.leagues_for(away) & teamindex.leagues_for(home) & _ENGLISH)
    return common.pop() if len(common) == 1 else "epl"


# ------------------------------------------------------------------ show names

# Leagues learned from a build's listings: show name -> league. "All-Time Games" names the
# league in some listings' categories, or uses full team names in others ("New York Yankees at
# Arizona Diamondbacks"); its "Giants at Angels" listing says neither, but is the same show.
_show_leagues: dict[str, str] = {}
_show_leagues_version = 0
SHOW_MIN_LISTINGS = 2  # listings of a show that must agree on its league
SHOW_MIN_SHARE = 0.8  # and the share of its game listings with a league that name that one
_SHOW_SEP = re.compile(r"\s+[-–|]\s+|:\s+")


def show_key(title: str | None, sub_title: str | None) -> str | None:
    """The show a listing belongs to: its title, or the title's lead-in when the matchup is in the
    title ("All-Time Games - 2004 ALCS Game 5: Yankees at Red Sox" is "All-Time Games")."""
    name = _SHOW_SEP.split((title or "").strip(), 1)[0]
    name = re.sub(r"\s+", " ", _LEADING_LIVE.sub("", name)).strip().lower()
    return name if len(name) >= 4 else None


def _fits_show_league(code: str, away: str, home: str, categories: list[str] | None) -> bool:
    """Both teams are known teams of the league's sport, at least one of them in the league itself
    (a team since relegated still counts: "Prem Classics: Man United v Leicester")."""
    if categories and any(_NOT_SPORT.search(c) for c in categories):
        return False
    sport = _SPORT.get(code, "soccer")
    leagues = [teamindex.leagues_for(away), teamindex.leagues_for(home)]
    leagues = [found or ({code} if teamindex.is_misspelled(t, code) else found) for t, found in zip((away, home), leagues)]
    if not all(any(_SPORT.get(c, "soccer") == sport for c in found) for found in leagues):
        return False
    return any(code in found for found in leagues)


def learn_show_leagues(listings) -> dict[str, str]:
    """Each show's league, from listings (dicts with title, sub_title, categories) whose league is
    said or told from full team names: at least 2 of them, and 80% of those with a league."""
    counts: dict[str, dict[str, int]] = {}
    seen = set()
    for d in listings:
        key = (d.get("title"), d.get("sub_title"), tuple(d.get("categories") or []))
        if key in seen:
            continue
        seen.add(key)
        show = show_key(d.get("title"), d.get("sub_title"))
        if not show:
            continue
        info = parse_sports(d.get("title"), d.get("sub_title"), d.get("categories"), hints=False)
        if info.league and info.home_team and info.away_team:
            per = counts.setdefault(show, {})
            per[info.league] = per.get(info.league, 0) + 1
    learned = {}
    for show, per in counts.items():
        code, n = max(per.items(), key=lambda x: x[1])
        if n >= SHOW_MIN_LISTINGS and n / sum(per.values()) >= SHOW_MIN_SHARE:
            learned[show] = code
    return learned


def show_leagues() -> dict[str, str]:
    return _show_leagues


def set_show_leagues(learned: dict[str, str]) -> None:
    global _show_leagues, _show_leagues_version
    if learned == _show_leagues:  # the same as the last build: parse_sports' answers still hold
        return
    _show_leagues = dict(learned)
    _show_leagues_version += 1


# A matchup a source ran into the start of the description, with nothing between: EPGenius's
# "Tottenham Hotspur v ArsenalBitter north London rivals …", "Chelsea vs LiverpoolPremier League 26/27.".
_GLUED = re.compile(r"(?<=[a-z0-9)])(?=[A-Z][a-z])")
_GLUED_SEP = re.compile(r"\s(?:vs?\.?|versus|at|@)\s", re.I)
GLUED_SPAN = 100  # characters of the description looked at


def matchup_in_description(d: dict) -> dict:
    """The listing with a matchup run into the start of its description moved to its subtitle,
    when it has no subtitle and its title names no teams: "Premier League", "Tottenham Hotspur v
    ArsenalBitter north London rivals …" becomes "Premier League", "Tottenham Hotspur v Arsenal",
    "Bitter north London rivals …". Both teams must be ones ESPN knows, so ordinary text that only
    looks run together ("Mack Z vs. Abby Lee Abby gives Brynn and JoJo …") is left alone."""
    desc = d.get("desc")
    if d.get("sub_title") or not desc or not _GLUED_SEP.search(desc, 0, GLUED_SPAN):
        return d
    title = d.get("title")
    known = parse_sports(title, None, hints=False)
    if known.away_team and known.home_team:
        return d
    for m in _GLUED.finditer(desc, 0, GLUED_SPAN):
        lead = desc[:m.start()].strip()
        if re.search(r"[.!?]\s", lead):
            break  # past the first sentence
        if not _GLUED_SEP.search(lead):
            continue
        info = parse_sports(title, lead, d.get("categories"), hints=False)
        teams = (info.away_team, info.home_team)
        if all(teams) and all(teamindex.leagues_for(t) for t in teams):
            return {**d, "sub_title": lead, "desc": desc[m.start():]}
    return d


def is_game(title: str | None, sub_title: str | None, categories: list[str] | None = None,
            league_code: str | None = None) -> bool:
    """Whether a listing is a game even without a sports category or title word: two teams and a
    league, said ("PL: Spurs v Arsenal") or told from the teams ("Boston Bruins vs. Florida Panthers")."""
    if categories and any(_NOT_SPORT.search(c) for c in categories):
        return False
    info = parse_sports(title, sub_title, categories, league_code)
    return bool(info.home_team and info.away_team and info.league is not None)
