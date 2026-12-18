"""Profile operations (D-102): read and save the user's height, birth date, sex and activity
factor, stored as `app_setting` rows (the only reader and writer of the `profile.*` keys; E1
reads `profile`). One transaction each, `user_id` and `today` passed in; refused input raises
`CatalogError`."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import Connection, Engine

from upkeep.domain.profile import SETTING_KEYS, Profile, from_settings, profile_draft, to_settings
from upkeep.storage import app_settings, db


@dataclass(frozen=True)
class ProfileForm:
    """The raw texts of the profile form (display units): cm, ISO date, sex key, « 1,20 »."""

    height: str | None = None
    birth_date: str | None = None
    sex: str | None = None
    sedentary_factor: str | None = None


def profile(engine: Engine, user_id: int) -> Profile:
    """The stored profile; a field never given (or stored unreadable) is None."""
    with db.read_transaction(engine) as connection:
        return profile_in(connection, user_id)


def profile_in(connection: Connection, user_id: int) -> Profile:
    """The stored profile read on `connection` (the one reader of the `profile.*` keys)."""
    return from_settings(app_settings.get_many(connection, user_id, SETTING_KEYS))


def save_profile(engine: Engine, user_id: int, form: ProfileForm, today: str) -> Profile:
    """Validate then store the profile in one transaction: a given field is put, an empty one
    is deleted (cleared). Returns what was saved; nothing is written when a field is refused."""
    saved = profile_draft(form.height, form.birth_date, form.sex, form.sedentary_factor, today)
    with engine.begin() as connection:
        for key, value in to_settings(saved).items():
            if value is None:
                app_settings.delete(connection, user_id, key)
            else:
                app_settings.put(connection, user_id, key, value)
    return saved
