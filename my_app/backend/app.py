from my_app.backend.constans import (
    ERROR_CODES,
    INITIAL_TOKENS,
    MINIMUM_BET,
    TOTAL_INITIAL_CARDS,
)
from my_app.backend.validators import is_valid_login_input, is_valid_registration_input
from sqlalchemy import or_
import os
import traceback
import uuid
import logging
from functools import wraps
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, session
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from itsdangerous import URLSafeTimedSerializer
from datetime import datetime, timedelta, timezone
from my_app.backend.bet_type import BetType
from my_app.backend.models import db, User
from my_app.backend.services.game_service import GameService
from my_app.backend.services.user_service import UserService
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.attributes import flag_modified

from my_app.backend.game import Game
from my_app.backend.game_serializer import GameSerializer
from my_app.backend.phase_state import PhaseState

load_dotenv()

# =========================================================================
# FLASK APPLICATION BASICS
# =========================================================================
base_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(base_dir, "..", ".."))
static_path = os.path.join(project_root, "my_app", "react", "dist")

if os.path.exists(static_path):
    app = Flask(__name__, static_folder=static_path, template_folder=static_path)
else:
    app = Flask(__name__)  # Helyi fejlesztéshez, ha nincs még buildelve a React
app.config["SECRET_KEY"] = os.environ.get(
    "FLASK_SECRET_KEY", "default-dev-secret-key-NEVER-USE-IN-PROD"
)
# Session permanencia beállítása
# app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=31)  # Például 31 nap
# app.config["SESSION_COOKIE_SECURE"] = False

app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=31)
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("VERCEL", "False") == "True"
app.config["SESSION_COOKIE_HTTPONLY"] = True

# Flask limiter inicializálás
limiter = Limiter(
    app=app,
    key_func=get_remote_address,
    default_limits=[
        "200 per day",
        "50 per hour",
    ],  # Alapértelmezett korlátok az egész appra
    storage_uri="memory://",  # Memóriában tárolja a számlálót
)

# =========================================================================
# DATABASE SETUP (NEON POSTGRES)
# =========================================================================
DATABASE_URL = os.environ.get(
    "DATABASE_URL_SIMPLE", "postgresql://player:pass@localhost:5433/baccarat_game"
)

app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URL
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

# Logging finomhangolás
log = logging.getLogger("werkzeug")
log.setLevel(logging.ERROR)

with app.app_context():
    db.create_all()


# =========================================================================
# AUTH DECORATORS
# =========================================================================
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user_id = session.get("user_id")
        if not user_id:
            return (
                jsonify(
                    {
                        "error": "ERROR: Invalid user session.",
                        "game_state_hint": "INVALID_USER_SESSION",
                    }
                ),
                401,
            )

        user = db.session.get(User, user_id)
        if not user:
            session.pop("user_id", None)
            return (
                jsonify(
                    {
                        "error": "ERROR: Invalid user session.",
                        "game_state_hint": "INVALID_USER_SESSION",
                    }
                ),
                401,
            )

        user.last_activity = datetime.now(timezone.utc)

        return f(user=user, *args, **kwargs)

    return decorated_function


def with_game_state(f):
    @wraps(f)
    def decorated_function(user, *args, **kwargs):
        # 1. Alapvető ellenőrzés
        if not user.current_game_state:
            return (
                jsonify(
                    {
                        "error": "Game state not initialized.",
                        "game_state_hint": "MISSING_GAME_STATE",
                    }
                ),
                400,
            )

        # 2. IDEMPOTENCIA ELLENŐRZÉS
        # Megpróbáljuk kiszedni a kulcsot a JSON body-ból
        data = request.get_json(silent=True) or {}
        ikey = data.get("idempotency_key")

        # Deszerializálunk (szükség van rá az idempotens válaszhoz is)
        game = Game.deserialize(user.current_game_state)

        if ikey and user.idempotency_key == ikey:
            # Ha a kulcs egyezik, nem futtatjuk le a függvényt (f),
            # csak visszaadjuk az aktuális állapotot.
            return (
                jsonify(
                    {
                        "status": "success",
                        "idempotent": True,
                        "current_tokens": user.tokens,
                        "game_state": GameSerializer.serialize_by_context(
                            game, request.path
                        ),
                        "history": user.history,
                    }
                ),
                200,
            )

        # 3. A végpont végrehajtása
        kwargs["user"] = user
        kwargs["game"] = game

        response = f(*args, **kwargs)

        # 4. Automatikus mentés és Idempotencia kulcs frissítése
        status_code = 200
        if isinstance(response, tuple):
            status_code = response[1]
        elif hasattr(response, "status_code"):
            status_code = response.status_code

        if 200 <= status_code < 300:
            user.current_game_state = game.serialize()
            # Itt mentjük el az új kulcsot, hogy a következő azonos kérést már megfogjuk
            if ikey:
                user.idempotency_key = ikey
            db.session.commit()

        return response

    return decorated_function


def with_game_service(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # Feltételezzük, hogy a 'game' már ott van a kwargs-ban
        # (amit az előző dekorátor betett)
        db_session = db.session
        service = GameService(db_session)

        # Hozzáadjuk a game_service-t a paraméterekhez
        kwargs["game_service"] = service

        return f(*args, **kwargs)

    return decorated_function


def with_user_service(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        db_session = db.session
        service = UserService(db_session)

        # Hozzáadjuk a user_service-t a paraméterekhez
        kwargs["user_service"] = service

        return f(*args, **kwargs)

    return decorated_function


def api_error_handler(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        try:
            return f(*args, **kwargs)  # Meghívjuk az eredeti végpont függvényt

        except ValueError as e:
            error_msg = str(e)
            db.session.rollback()

            if error_msg in ERROR_CODES:
                return jsonify({"status": error_msg}), 200

            game = kwargs.get("game")
            user = kwargs.get("user")

            response_data = {
                "status": "error",
                "message": str(e),
                "game_state_hint": "CLIENT_ERROR_SPECIFIC",
            }

            if game:
                # Hiba esetén is a kontextusnak megfelelő állapotot küldjük
                response_data["game_state"] = GameSerializer.serialize_by_context(
                    game, request.path
                )
            if user:
                response_data["current_tokens"] = user.tokens

            return jsonify(response_data), 400

        except Exception as e:
            db.session.rollback()
            print(f"Váratlan szerver hiba az API végponton: {e}")
            print("--- RÉSZLETES HIBAÜZENET ---")
            traceback.print_exc()
            print("----------------------------")
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": "CRITICAL SERVER ERROR",
                        "game_state_hint": "SERVER_ERROR_GENERIC",
                    }
                ),
                500,
            )

    return decorated_function


# =========================================================================
# HELPER FOR API's
# =========================================================================
def _load_or_init_user_game(
    user: User, user_service, commit_if_created: bool = False
) -> Game:
    raw_game = user.current_game_state
    if raw_game:
        return (
            Game.deserialize(raw_game)
            if isinstance(raw_game, (dict, str))
            else raw_game
        )

    game = Game()
    user.current_game_state = game.serialize()
    flag_modified(user, "current_game_state")
    if commit_if_created:
        user_service.db.commit()
    return game


def _clear_bets(game) -> None:
    if game and isinstance(getattr(game, "bets", None), dict):
        for key in game.bets:
            game.bets[key] = 0


def _reset_user_to_fresh_betting_game(user: User, user_service) -> None:
    user.history = []
    user.roadmap_matrix = []
    user.last_coords = {}
    flag_modified(user, "history")
    flag_modified(user, "roadmap_matrix")
    flag_modified(user, "last_coords")

    game = _load_or_init_user_game(user, user_service, commit_if_created=False)

    orphan_bets_total = _calculate_bets_total(game)
    if orphan_bets_total > 0:
        user.tokens = (user.tokens or 0) + orphan_bets_total
        flag_modified(user, "tokens")
        _clear_bets(game)

    game.clear_up()
    game.target_phase = PhaseState.BETTING
    game.deck = [None] * TOTAL_INITIAL_CARDS
    game.deck_len = len(game.deck)
    user.current_game_state = game.serialize()
    flag_modified(user, "current_game_state")


def _resolve_conflict_user_balance(user, is_target: bool = False):
    tokens = user.tokens if user and user.tokens else 0
    bets_total = 0
    game = None

    if user and user.current_game_state:
        raw_game = user.current_game_state
        game = (
            Game.deserialize(raw_game)
            if isinstance(raw_game, (dict, str))
            else raw_game
        )
        bets_total = _calculate_bets_total(game)

    if is_target and user:
        if game is not None:
            _clear_bets(game)
        user.tokens = tokens + bets_total

    return tokens + bets_total, bets_total, game


def _calculate_bets_total(game) -> int | float:
    if not game or not isinstance(getattr(game, "bets", None), dict):
        return 0
    return sum(
        value
        for key, value in game.bets.items()
        if key != "TOTAL"
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
    )


def finalize_auth_state_response(
    state,
    user_service,
    extra_payload=None,
    include_user_identity=False,
    game_state_hint=None,
):
    if state["status"] == "CONFLICT":
        target_user = state["target_user"]
        guest_user = state["guest_user"]

        if target_user:
            session["pending_target_user_id"] = str(target_user.id)
            session.permanent = True

        target_phase = PhaseState.CONFLICT

        target_balance, target_bets_total, target_game = _resolve_conflict_user_balance(
            target_user, is_target=True
        )
        guest_balance, _, guest_game = _resolve_conflict_user_balance(
            guest_user, is_target=False
        )

        should_commit = False

        if target_user and target_game is not None and target_bets_total > 0:
            target_user.current_game_state = target_game.serialize()
            flag_modified(target_user, "current_game_state")
            should_commit = True

        if guest_user and guest_game is not None:
            guest_game.target_phase = target_phase
            guest_user.current_game_state = guest_game.serialize()
            flag_modified(guest_user, "current_game_state")
            should_commit = True

        if should_commit:
            user_service.db.commit()

        payload = {
            "status": state["status"],
            "game_state": {"target_phase": target_phase.value},
            "conflict_data": {
                "existing_user": {
                    "balance": target_balance,
                },
                "current_session": {
                    "balance": guest_balance,
                },
            },
        }
        if game_state_hint:
            payload["game_state_hint"] = game_state_hint
        if extra_payload:
            payload.update(extra_payload)
        return jsonify(payload), 200

    user = state["user"]
    session["user_id"] = str(user.id)
    session.permanent = True

    game = _load_or_init_user_game(user, user_service, commit_if_created=False)
    game.target_phase = PhaseState.BETTING
    user.current_game_state = game.serialize()
    flag_modified(user, "current_game_state")
    user_service.db.commit()

    payload = {
        "status": "success",
        "game_state": GameSerializer.serialize_by_context(game, request.path),
        "current_tokens": user.tokens,
        "is_guest": user.is_guest,
        "username": user.user_name,
        "client_id": user.client_id,
    }
    if include_user_identity:
        payload["username"] = user.user_name
        payload["client_id"] = user.client_id
    if game_state_hint:
        payload["game_state_hint"] = game_state_hint
    if extra_payload:
        payload.update(extra_payload)
    return jsonify(payload), 200


def _build_init_session_response(user: User) -> dict:
    raw_game = user.current_game_state
    game = (
        Game.deserialize(raw_game)
        if isinstance(raw_game, (dict, str))
        else (raw_game or Game())
    )

    game.bets["TOTAL"] = _calculate_bets_total(game)

    return {
        "status": "success",
        "client_id": user.client_id,
        "tokens": user.tokens,
        "is_guest": user.is_guest,
        "game_state": GameSerializer.serialize_by_context(game, request.path),
        "history": [],
        "game_state_hint": "USER_SESSION_INITIALIZED",
        "total_initial_cards": TOTAL_INITIAL_CARDS,
    }


def _build_user_success_response(
    user: User,
    game: Game,
    extra_payload: dict | None = None,
    include_user_identity: bool = False,
    game_state_hint: str | None = None,
    include_history: bool = False,
) -> tuple:
    payload = {
        "status": "success",
        "game_state": GameSerializer.serialize_by_context(game, request.path),
        "current_tokens": user.tokens if user.tokens is not None else 0,
        "is_guest": bool(user.is_guest),
    }

    if include_user_identity:
        payload["client_id"] = user.client_id
        if not user.is_guest and user.user_name is not None:
            payload["username"] = user.user_name

    if game_state_hint is not None:
        payload["game_state_hint"] = game_state_hint

    if include_history:
        payload["history"] = user.history

    if extra_payload:
        payload.update(extra_payload)

    return jsonify(payload), 200


@app.route("/")
def index():
    return render_template("index.html")


# =========================================================================
# GAME API ENDPOINTS
# =========================================================================
# 0/1
@app.route("/api/initialize_session", methods=["POST"])
@api_error_handler
def initialize_session():
    """
    Új, hitelesítés nélküli vendég session inicializálása.
    """
    data = request.get_json() or {}
    raw_key = data.get("idempotency_key")
    clean_key = (
        raw_key.strip() if isinstance(raw_key, str) and raw_key.strip() else None
    )

    if clean_key:
        existing_user = User.query.filter_by(idempotency_key=clean_key).first()
        if existing_user:
            session["user_id"] = str(existing_user.id)
            session.permanent = True
            return jsonify(_build_init_session_response(existing_user)), 200

    initial_game = Game()
    initial_game.is_session_init = True

    user = User(
        is_guest=True,
        tokens=INITIAL_TOKENS,
        current_game_state=initial_game.serialize(),
        idempotency_key=clean_key,
    )

    try:
        db.session.add(user)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if clean_key:
            existing_user = User.query.filter_by(idempotency_key=clean_key).first()
            if existing_user:
                session["user_id"] = str(existing_user.id)
                session.permanent = True
                return jsonify(_build_init_session_response(existing_user)), 200
        raise

    session["user_id"] = str(user.id)
    session.permanent = True
    return jsonify(_build_init_session_response(user)), 200


# 0/2
@app.route("/api/check_session", methods=["POST"])
@api_error_handler
@with_user_service
def check_session(user_service):
    user = user_service.handle_check_session(session, request)

    if not user:
        return (
            jsonify(
                {
                    "status": "not_logged_in",
                    "game_state": {"target_phase": PhaseState.LOADING.value},
                }
            ),
            200,
        )

    game = _load_or_init_user_game(user, user_service, commit_if_created=False)
    return _build_user_success_response(
        user,
        game,
        include_user_identity=True,
        game_state_hint="SESSION_LOADED",
        include_history=True,
    )


# 0/3
@app.route("/api/register", methods=["POST"])
@api_error_handler
@with_user_service
def handle_register(user_service):
    data = request.get_json() or {}
    email = data.get("email")
    username = data.get("username")
    password = data.get("password")

    clean_email = email.strip() if isinstance(email, str) else ""
    clean_username = username.strip() if isinstance(username, str) else ""
    current_user_id = session.get("user_id")

    if not is_valid_registration_input(clean_email, clean_username, password):
        return jsonify({"status": "IC"}), 200

    try:
        user = user_service.handle_user_register(
            clean_email, clean_username, password, current_user_id
        )
    except ValueError as e:
        error_code = str(e)
        return jsonify({"status": error_code}), 200

    session["user_id"] = str(user.id)
    session.permanent = True

    game = _load_or_init_user_game(user, user_service, commit_if_created=True)
    return _build_user_success_response(
        user,
        game,
        include_user_identity=True,
        game_state_hint="REGISTER_SUCCESS",
        include_history=False,
    )


# 0/4
@app.route("/api/login", methods=["POST"])
@api_error_handler
@with_user_service
@with_game_service
def handle_login(user_service, game_service):
    data = request.get_json() or {}
    identifier = data.get("identifier")
    password = data.get("password")

    clean_identifier = identifier.strip() if isinstance(identifier, str) else identifier

    if not is_valid_login_input(clean_identifier, password):
        return jsonify({"status": "IC"}), 200

    current_user_id = session.get("user_id")

    try:
        state = user_service.handle_user_login(
            clean_identifier, password, current_user_id
        )
    except ValueError as e:
        return jsonify({"status": str(e)}), 200

    if state["status"] == "success":
        user = state["user"]
        game_service.reset_game_data(user)
        flag_modified(user, "history")
        flag_modified(user, "roadmap_matrix")
        flag_modified(user, "last_coords")

        raw_game = user.current_game_state
        game = (
            Game.deserialize(raw_game)
            if isinstance(raw_game, (dict, str))
            else raw_game
        )

        if game is not None:
            game.clear_up()
            game.target_phase = PhaseState.BETTING
            game.deck = [None] * TOTAL_INITIAL_CARDS
            user.current_game_state = game.serialize()
            flag_modified(user, "current_game_state")

    return finalize_auth_state_response(
        state,
        user_service,
        include_user_identity=True,
        game_state_hint="LOGIN_SUCCESS",
    )


# 0/5
@app.route("/api/reset_password/<token>", methods=["POST"])
@api_error_handler
@with_user_service
def reset_password(token, user_service):
    if not token or not str(token).strip():
        return jsonify({"status": "IC"}), 200

    serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"])

    # I. Jelszóváltoztatás
    try:
        # A token 5 percig (300 másodpercig) érvényes
        identifier = serializer.loads(token, salt="password-reset-salt", max_age=300)
    except Exception:
        return jsonify({"error": "The link is invalid or has expired."}), 400

    data = request.get_json() or {}
    new_password = data.get("password")

    if not new_password or not new_password.strip():
        return jsonify({"status": "IC"}), 200

    # régi mentett van-e
    target_user = user_service.get_user_by_identifier(identifier)
    if not target_user:
        return jsonify({"status": "IC"}), 200

    user_service.update_password(target_user, new_password)

    # II. User/ek ellenőrzése - conflict?
    # jelenlegi
    current_user_id = session.get("user_id")

    try:
        state = user_service.resolve_session_and_game_on_auth(
            target_user, current_user_id
        )

        if state.get("status") == "success":
            _reset_user_to_fresh_betting_game(state["user"], user_service.db)
            user_service.db.commit()

    except ValueError as e:
        return jsonify({"status": str(e)}), 200

    return finalize_auth_state_response(
        state,
        user_service,
        include_user_identity=True,
        game_state_hint="PASSWORD_SUCCESSFULLY_CHANGED",
    )


# 0/6
@app.route("/api/forgot_password", methods=["POST"])
@limiter.limit(
    "5 per minute",
    key_func=lambda: (
        val.strip()
        if isinstance(
            val := (request.get_json(silent=True) or {}).get("identifier"), str
        )
        and val.strip()
        else get_remote_address()
    ),
)
@api_error_handler
@with_user_service
def forgot_password(user_service):
    data = request.get_json(silent=True) or {}
    identifier = data.get("identifier")
    clean_identifier = identifier.strip() if isinstance(identifier, str) else ""
    if not clean_identifier:
        return jsonify({"status": "IC"}), 200

    user = user_service.get_user_by_identifier(clean_identifier)
    if not user:
        return jsonify({"status": "IC"}), 200

    try:
        serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"])
        token = serializer.dumps(clean_identifier, salt="password-reset-salt")
    except Exception:
        return jsonify({"status": "IC"}), 200

    return (
        jsonify(
            {
                "status": "success",
                "game_state": {"target_phase": PhaseState.FORGOT_PASSWORD},
                "token": token,
            }
        ),
        200,
    )


# 0/7
@app.route("/api/handle_conflict", methods=["POST"])
@api_error_handler
@with_user_service
@with_game_service
def handle_conflict(user_service, game_service):
    data = request.get_json() or {}
    version_new = data.get("version_new")

    current_user_id = session.get("user_id")
    target_user_id = session.get("pending_target_user_id")  # régi adat

    if not target_user_id or not current_user_id:
        session.pop("pending_target_user_id", None)
        return jsonify({"status": "EXPIRED_TOKEN"}), 200

    try:
        user = user_service.handle_conflict(
            current_user_id, target_user_id, version_new
        )
    except ValueError as e:
        return jsonify({"status": str(e)}), 200

    session.pop("pending_target_user_id", None)
    session["user_id"] = str(
        user.id
    )  # Frissítjük a sessiont a végleges célfiók ID-jára

    if not version_new:
        game_service.reset_game_data(user)
        flag_modified(user, "history")
        flag_modified(user, "roadmap_matrix")
        flag_modified(user, "last_coords")

    game = _load_or_init_user_game(user, user_service, commit_if_created=False)
    game.target_phase = PhaseState.BETTING
    user.current_game_state = game.serialize()
    flag_modified(user, "current_game_state")
    user_service.db.commit()

    return _build_user_success_response(
        user,
        game,
        include_user_identity=True,
        game_state_hint="CONFLICT_SUCCESSFULLY_RESOLVED",
        include_history=True,
    )


# 1
@app.route("/api/bet", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def bet(user, game):
    data = request.get_json() or {}
    bet_amount = data.get("bet", 0)
    bet_type = data.get("type")

    if bet_type is None:
        return jsonify({"status": "error"}), 400

    hint = "BET_SUCCESSFULLY_PLACED"

    try:
        # 1. VALIDÁCIÓ: Tét összegének ellenőrzése
        if not isinstance(bet_amount, (int, float)) or bet_amount < MINIMUM_BET:
            hint = "INVALID_BET_AMOUNT"

        # 2. VALIDÁCIÓ: Van-e elég zseton
        elif user.tokens < bet_amount:
            hint = "INSUFFICIENT_TOKENS"

        # 3. VALIDÁCIÓ: Típus konverzió (mivel a frontendről már szám jön!)
        elif bet_type is None:
            hint = "MISSING_BET_TYPE"

        else:
            enum_type = BetType(int(bet_type))
            bet_type_name = enum_type.name  # pl. "PLAYER", "BANKER", "TIE"

            current_player_bet = game.bets.get("PLAYER", 0)
            current_banker_bet = game.bets.get("BANKER", 0)

            # 4. VALIDÁCIÓ: Egymást kizáró tétek (PLAYER vs BANKER)
            if bet_type_name == "PLAYER" and current_banker_bet > 0:
                hint = "PLAYER_BET_BLOCKED_BY_BANKER"
            elif bet_type_name == "BANKER" and current_player_bet > 0:
                hint = "BANKER_BET_BLOCKED_BY_PLAYER"
            # 5. VALIDÁCIÓ: Mellékfogadás ellenőrzése (fő tét mellett)
            elif bet_type_name not in ["PLAYER", "BANKER"] and (
                current_player_bet == 0 and current_banker_bet == 0
            ):
                hint = "MAIN_BET_REQUIRED"
            # HA MINDEN LÉPÉS SIKERES, CSAK AKKOR HAJTJUK VÉGRE A FOGADÁST
            else:
                game.set_bet(bet_amount, bet_type)
                user.tokens -= bet_amount

    except (ValueError, TypeError):
        hint = "INVALID_BET_TYPE"

    return (
        jsonify(
            {
                "status": "success",
                "current_tokens": user.tokens,
                "is_guest": user.is_guest if user else True,
                "username": user.user_name,
                "game_state": GameSerializer.serialize_by_context(game, request.path),
                "history": user.history,
                "game_state_hint": hint,
            }
        ),
        200,
    )


# 2
@app.route("/api/retake_bet", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def retake_bet(user, game):
    data = request.get_json() or {}
    bet_type = data.get("type")

    if bet_type is None:
        return jsonify({"status": "error"}), 400
    else:
        try:
            enum_type = BetType(int(bet_type))
            bet_type_name = enum_type.name  # pl. "P_PAIR"

            bet_amount = game.bets.get(bet_type_name, 0)
            if bet_amount > 0:
                amount_to_return = game.clear_bet_by_type(bet_type)
                user.tokens += amount_to_return
                hint = "BET_SUCCESSFULLY_RETAKEN"

        except (ValueError, TypeError):
            hint = "INVALID_BET_TYPE"

    return (
        jsonify(
            {
                "status": "success",
                "current_tokens": user.tokens,
                "is_guest": user.is_guest if user else True,
                "username": user.user_name,
                "game_state": GameSerializer.serialize_by_context(game, request.path),
                "history": user.history,
                "game_state_hint": hint,
            }
        ),
        200,
    )


# 3
@app.route("/api/create_deck", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def create_deck(user, game):
    game.create_deck()

    service = GameService(db.session)
    service.reset_game_data(user)

    return (
        jsonify(
            {
                "status": "success",
                "current_tokens": user.tokens,
                "is_guest": user.is_guest,
                "game_state": GameSerializer.serialize_by_context(game, request.path),
                "game_state_hint": "DECK_CREATED",
            }
        ),
        200,
    )


# 4
@app.route("/api/shoe_cut", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def shoe_cut(user, game):
    data = request.get_json() or {}
    cut_index = data.get("cut")

    initial_cards = TOTAL_INITIAL_CARDS

    if not isinstance(cut_index, int):
        raise ValueError("Cut index must be an integer.")

    if not (2 <= cut_index <= initial_cards - 2):
        raise ValueError(f"Cut must be between 2 and {initial_cards - 2}.")

    game.shoe_cut(cut_index)

    return (
        jsonify(
            {
                "status": "success",
                "current_tokens": user.tokens,
                "game_state": GameSerializer.serialize_by_context(game, request.path),
                "game_state_hint": "DECK_SHIFTED",
            }
        ),
        200,
    )


# 5
@app.route("/api/start_game", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
@with_game_service
def start_game(user, game, game_service):
    current_player_bet = game.bets.get("PLAYER", 0)
    current_banker_bet = game.bets.get("BANKER", 0)

    # VALIDÁCIÓ: Főtét ellenőrzése
    if current_player_bet == 0 and current_banker_bet == 0:
        return (
            jsonify({"status": "error", "game_state_hint": "MAIN_BET_REQUIRED"}),
            400,
        )

    winner = game.initialize_new_round()
    game_service.play_round(user, game, winner)

    game_data = GameSerializer.serialize_by_context(game, request.path)

    if user.tokens <= 0 and game_data["bets"].get("TOTAL", 0) == 0:
        game_service.reset_game_data(user)
        game_data["final_phase"] = PhaseState.OUT_OF_TOKENS.value
    else:
        game_data["final_phase"] = PhaseState.BETTING.value

    return (
        jsonify(
            {
                "status": "success",
                "current_tokens": user.tokens,
                "username": user.user_name,
                "is_guest": user.is_guest,
                "game_state": game_data,
                "history": user.history,
                "game_state_hint": "NEW_ROUND_INITIALIZED",
            }
        ),
        200,
    )


# 6
@app.route("/api/set_restart", methods=["POST"])
@api_error_handler
@login_required
@with_game_state
def set_restart(user, game):
    game.restart_game()

    user.tokens = INITIAL_TOKENS

    return (
        jsonify(
            {
                "status": "success",
                "current_tokens": user.tokens,
                "is_guest": user.is_guest,
                "game_state": GameSerializer.serialize_by_context(game, request.path),
                "game_state_hint": "HIT_RESTART",
            }
        ),
        200,
    )


# 7
@app.route("/api/force_restart", methods=["POST"])
@api_error_handler
@login_required
def force_restart_by_client_id(user):
    session.clear()
    session["user_id"] = user.id
    session.permanent = True

    game = (
        Game.deserialize(user.current_game_state) if user.current_game_state else None
    )

    return (
        jsonify(
            {
                "status": "success",
                "current_tokens": user.tokens,
                "is_guest": user.is_guest,
                "game_state": GameSerializer.serialize_by_context(game, request.path),
                "history": user.history,
                "game_state_hint": "FORCE_RESTART_SUCCESSFUL",
            }
        ),
        200,
    )


# 11 dedicated cron
@app.route("/api/cron/cleanup-guests", methods=["GET"])
@with_user_service
def cron_cleanup_guests(user_service):
    # Vercel Cron biztonsági ellenőrzés
    auth_header = request.headers.get("Authorization")
    cron_secret = os.environ.get("CRON_SECRET")

    if not cron_secret or auth_header != f"Bearer {cron_secret}":
        return jsonify({"error": "Unauthorized"}), 401

    try:
        deleted_count = user_service.delete_old_guests()
        return (
            jsonify(
                {
                    "status": "success",
                    "message": f"Successfully deleted {deleted_count} old guest accounts.",
                }
            ),
            200,
        )
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


# 12
@app.route("/api/update_username", methods=["POST"])
@api_error_handler
@with_user_service
def update_username(user_service):
    data = request.get_json() or {}
    new_username = data.get("username")
    current_user_id = session.get("user_id")

    if not current_user_id:
        return jsonify({"status": "IC"}), 200

    user = user_service.db.query(User).get(current_user_id)
    if not user:
        return jsonify({"status": "IC"}), 200

    updated_user = user_service.update_username(user, new_username)
    if not updated_user:
        return jsonify({"status": "IC"}), 200

    raw_game = getattr(user, "current_game_state", None)
    if raw_game:
        game = (
            Game.deserialize(raw_game)
            if isinstance(raw_game, (dict, str))
            else raw_game
        )
    else:
        game = Game()
        user.current_game_state = game.serialize()
        user_service.db.commit()

    return (
        jsonify(
            {
                "status": "success",
                "game_state": GameSerializer.serialize_by_context(game, request.path),
                "current_tokens": user.tokens,
                "is_guest": user.is_guest,
                "username": user.user_name,
            }
        ),
        200,
    )
