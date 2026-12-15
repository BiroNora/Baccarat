from my_app.backend.constans import MAX_USERNAME_LENGTH, TOTAL_INITIAL_CARDS, USERNAME_PATTERN
from my_app.backend.phase_state import PhaseState
from sqlalchemy import or_

from my_app.backend.app import User
from my_app.backend.game import Game
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.orm.attributes import flag_modified

from datetime import datetime, timedelta, timezone


class UserService:
    def __init__(self, db_session):
        self.db = db_session

    def handle_user_register(self, email, username, password, current_user_id=None):
        user = None
        if current_user_id:
            user = self.db.query(User).get(current_user_id)

        if user and not user.is_guest:
            raise ValueError("IC")

        existing_user = (
            self.db.query(User)
            .filter(or_(User.email == email, User.user_name == username))
            .first()
        )

        if existing_user:
            raise ValueError("UAE")  # User Already Exists

        if user and user.is_guest:
            # HA VAN MÁR SESSION: Frissítjük a meglévő vendég fiókot (megtartva a tokeneket és a játékállapotot!)
            user.email = email
            user.user_name = username
            user.password_hash = generate_password_hash(password)
            user.is_guest = False
        else:
            initial_game = Game()
            user = User(
                email=email,
                user_name=username,
                password_hash=generate_password_hash(password),
                is_guest=False,
                current_game_state=initial_game.serialize(),
            )
            self.db.add(user)

        self.db.commit()

        return user

    def resolve_session_and_game_on_auth(self, target_user: User, current_user_id=None):
        session_user = None
        if current_user_id and str(current_user_id) != str(target_user.id):
            candidate = self.db.query(User).get(current_user_id)

            if candidate and candidate.is_guest:
                session_user = candidate

        if session_user:
            db_raw = target_user.current_game_state
            session_raw = session_user.current_game_state

            has_db_game = bool(db_raw) and db_raw != {}
            has_session_game = bool(session_raw) and session_raw != {}

            if has_db_game and has_session_game:
                return {
                    "status": "CONFLICT",
                    "target_user": target_user,
                    "guest_user": session_user,
                }

            # Nincs konfliktus: ha volt játék a vendégnél, átadjuk a célfióknak
            if has_session_game and not has_db_game:
                target_user.current_game_state = session_raw
                flag_modified(target_user, "current_game_state")

            self.db.delete(session_user)

        target_user.is_guest = False
        self.db.commit()

        return {"status": "success", "user": target_user, "guest_user": None}

    def handle_user_login(self, identifier, password, current_user_id=None):
        # Van-e mentett adat
        target_user = (
            self.db.query(User)
            .filter(or_(User.email == identifier, User.user_name == identifier))
            .first()
        )

        if not target_user or not check_password_hash(
            target_user.password_hash, password
        ):
            raise ValueError("IC")  # Invalid Credentials

        return self.resolve_session_and_game_on_auth(target_user, current_user_id)

    def handle_check_session(self, session, request):
        """
        Ellenőrzi a session vagy süti alapján, hogy van-e aktív felhasználó.
        """
        user_id = session.get("user_id") or request.cookies.get("user_id")

        if not user_id:
            print("68 NO USER!!!!!")
            return None

        return self.db.query(User).filter_by(id=user_id).first()

    def update_password(self, user, password: str):
        user.password_hash = generate_password_hash(password)
        self.db.commit()

    def get_user_by_identifier(self, identifier: str):
        if not identifier or not identifier.strip():
            raise ValueError("IC")

        identifier = identifier.strip()

        if "@" in identifier:
            user = self.db.query(User).filter_by(email=identifier).first()
        else:
            user = self.db.query(User).filter_by(user_name=identifier).first()

        if not user:
            raise ValueError("IC")

        return user

    def handle_conflict(self, current_user_id, target_user_id, version_new):
        # régi mentett
        target_user = self.db.query(User).get(target_user_id)

        # jelenlegi
        session_user = (
            self.db.query(User).get(current_user_id) if current_user_id else None
        )

        if not target_user:
            raise ValueError("IC")

        if version_new and (not session_user or not session_user.is_guest):
            raise ValueError("CONFLICT_FAILED")

        if session_user and session_user.is_guest:
            game_instance = None

            if version_new:
                # 1. eset: Az új (vendég sessionben lévő) állapot nyer
                target_user.tokens = session_user.tokens

                target_user.history = list(session_user.history or [])
                target_user.roadmap_matrix = list(session_user.roadmap_matrix or [])
                target_user.last_coords = dict(session_user.last_coords or {})
                flag_modified(target_user, "history")
                flag_modified(target_user, "roadmap_matrix")
                flag_modified(target_user, "last_coords")

                if session_user.current_game_state:
                    raw_game = session_user.current_game_state
                    game_instance = (
                        Game.deserialize(raw_game)
                        if isinstance(raw_game, (dict, str))
                        else raw_game
                    )

            else:
                if target_user and target_user.current_game_state:
                    raw_game = target_user.current_game_state
                    game_instance = (
                        Game.deserialize(raw_game)
                        if isinstance(raw_game, (dict, str))
                        else raw_game
                    )

                    if game_instance is not None:
                        game_instance.deck = [None] * TOTAL_INITIAL_CARDS
                        game_instance.deck_len = len(game_instance.deck)

            if game_instance is not None:
                target_user.current_game_state = game_instance.serialize()
                flag_modified(target_user, "current_game_state")

            self.db.delete(session_user)  # A vendégfiók törlése

        target_user.is_guest = False
        self.db.commit()

        return target_user

    def update_username(self, user, new_username):
        if (
            not user
            or not new_username
            or not isinstance(new_username, str)
            or len(new_username) > MAX_USERNAME_LENGTH
            or not USERNAME_PATTERN.fullmatch(new_username)
        ):
            return None

        existing = self.db.query(User).filter(User.user_name == new_username).first()
        if existing and existing.id != user.id:
            return None

        user.user_name = new_username
        self.db.commit()

        return user

    def delete_old_guests(self):
        """
        Törli azokat a vendég fiókokat, amelyek 2 napnál régebben voltak aktívak.
        """
        # Kiszámoljuk a 2 nappal ezelőtti időpontot (timezone-aware módon)
        threshold = datetime.now(timezone.utc) - timedelta(days=2)

        # Lekérdezzük és töröljük a felesleges vendégeket
        deleted_count = (
            self.db.query(User)
            .filter(User.is_guest == True, User.last_activity < threshold)
            .delete(synchronize_session=False)
        )

        self.db.commit()
        return deleted_count
