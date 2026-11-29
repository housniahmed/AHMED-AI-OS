import os
from uuid import uuid4
from threading import Event
from concurrent.futures import ThreadPoolExecutor
import pytest
from core.persistence.connection import PostgresDatabase
from core.persistence.identity_service import PostgresIdentityService
from core.identity.models import UserIdentity
from core.persistence.conversation_service import PostgresConversationService

def test_concurrent_turn_and_integrity():
    dsn=os.getenv("TEST_RUNTIME_DATABASE_URL")
    if not dsn:
        pytest.skip("runtime database required")
    import psycopg
    db=PostgresDatabase(dsn)
    owner=uuid4()
    PostgresIdentityService(db,owner).create(UserIdentity(user_id=owner,display_name="CI"))
    started,release=Event(),Event()
    class Provider:
        def respond(self,c,m):
            started.set()
            assert release.wait(10)
            return "answer"
    s=PostgresConversationService(db,owner,Provider())
    c=s.create(owner)
    key=uuid4()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(s.send,c.id,"question",key)
        try:
            assert started.wait(10)
            second=PostgresConversationService(PostgresDatabase(dsn),owner,Provider())
            assert second.unresolved(c.id)[0]["state"]=="processing"
            with pytest.raises(RuntimeError):
                second.send(c.id,"question",key)
            with pytest.raises(RuntimeError):
                second.send(c.id,"other",uuid4())
        finally:
            release.set()
        assert future.result(timeout=10).message.content=="answer"
    assert s.unresolved(c.id)==[]
    page=s.history_page(c.id,1)
    assert page["messages"][0].content=="answer"
    assert s.history_page(c.id,1,page["next_before"])["messages"][0].content=="question"
    with pytest.raises(psycopg.errors.RaiseException):
        with db.transaction(owner) as conn, conn.cursor() as cur:
            cur.execute("UPDATE conversation_turns SET state='processing',reply_message_id=NULL WHERE conversation_id=%s",(c.id,))
    assert s.send(c.id,"question",key).message.content=="answer"
