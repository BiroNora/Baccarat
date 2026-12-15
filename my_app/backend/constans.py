import re

VALID_BET_TYPES = ["PLAYER", "BANKER", "TIE", "PANDA", "DRAGON", "P_PAIR", "B_PAIR"]
ROUND_RESULTS = [
    "winner",
    "is_natural",
    "is_dragon",
    "is_panda",
    "is_p_pair",
    "is_b_pair",
    "is_perfect_p_pair",
    "is_perfect_b_pair",
    "tie_count",
]

NUM_DECKS = 8
CARDS_IN_DECK = 52
TOTAL_INITIAL_CARDS = NUM_DECKS * CARDS_IN_DECK

MINIMUM_BET = 1
INITIAL_TOKENS = 1000
ERROR_CODES = ("IC", "IU", "UAE", "CONFLICT")

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 64
PASSWORD_REGEX_UPPER = r"[A-Z]"
PASSWORD_REGEX_LOWER = r"[a-z]"
PASSWORD_REGEX_NUM = r"\d"

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_]{3,25}$")
MAX_USERNAME_LENGTH = 25
MAX_EMAIL_LENGTH = 255
