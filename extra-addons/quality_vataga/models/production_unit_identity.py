"""Unforgeable tokens for physical-label metadata, never stock permissions."""

UNIT_IDENTITY_CONTEXT = 'quality_vataga_unit_identity'
UNIT_IDENTITY_OPERATION = object()


def identity_internal(env):
    return env.context.get(UNIT_IDENTITY_CONTEXT) is UNIT_IDENTITY_OPERATION


def identity_context(env):
    return dict(env.context, **{UNIT_IDENTITY_CONTEXT: UNIT_IDENTITY_OPERATION})
