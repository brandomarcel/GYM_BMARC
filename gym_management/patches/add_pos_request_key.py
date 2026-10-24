"""Add the GYM sale idempotency key to Lite's POS sale note."""

from gym_management.install import ensure_pos_fields


def execute():
	ensure_pos_fields()
