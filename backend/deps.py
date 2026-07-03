"""
This reference build has no login/auth layer -- it's meant to be cloned and run
by one person against their own database, not a multi-tenant deployment. Every
request resolves to the same fixed demo user so the DB schema (which is keyed
on user_id throughout) doesn't need to change to work here.

If you're adapting this into a real multi-user product, this is the file to
replace with real authentication -- swap get_current_user for a dependency
that verifies a real session/token and returns the actual user's id.
"""

DEMO_USER_ID = "00000000-0000-0000-0000-000000000001"


async def get_current_user() -> str:
    return DEMO_USER_ID
