import os
from uuid import uuid4
import pytest
from core.persistence.connection import PostgresDatabase
from core.persistence.identity_service import PostgresIdentityService
from core.identity.models import UserIdentity
from core.persistence.conversation_service import PostgresConversationService

def test_turn_replay_and_failure():
    dsn=os.getenv("TEST_RUNTIME_DATABASE_URL")
    if not dsn:
        pytest.skip("runtime database required")
    db=PostgresDatabase(dsn)
    owner=uuid4()
    PostgresIdentityService(db,owner).create(UserIdentity(user_id=owner,display_name="CI"))
    calls=[]
    class Provider:
        def respond(self,c,m):
            calls.append(m.content)
            if m.content=="fail":
                raise RuntimeError("provider failure")
            return "answer"
    s=PostgresConversationService(db,owner,Provider())
    c=s.create(owner)
    key=uuid4()
    a=s.send(c.id,"hello",key)
    s=PostgresConversationService(PostgresDatabase(dsn),owner,Provider())
    b=s.send(c.id,"hello",key)
    assert a.message==b.message
    assert calls==["hello"]
    with pytest.raises(ValueError):
        s.send(c.id,"changed",key)
    fail=uuid4()
    with pytest.raises(RuntimeError):
        s.send(c.id,"fail",fail)
    with pytest.raises(RuntimeError):
        s.send(c.id,"fail",fail)
    with pytest.raises(RuntimeError):
        s.send(c.id,"new",uuid4())
    assert calls==["hello","fail"]
    assert len(s.history(c.id))==3
