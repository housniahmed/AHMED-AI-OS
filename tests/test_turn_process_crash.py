import os
import subprocess
import sys
from uuid import uuid4
import pytest
from core.persistence.connection import PostgresDatabase
from core.persistence.identity_service import PostgresIdentityService
from core.identity.models import UserIdentity
from core.persistence.conversation_service import PostgresConversationService

def test_abrupt_turn_crash():
    dsn=os.getenv("TEST_RUNTIME_DATABASE_URL")
    if not dsn:
        pytest.skip("runtime database required")
    owner=uuid4()
    db=PostgresDatabase(dsn)
    PostgresIdentityService(db,owner).create(UserIdentity(user_id=owner,display_name="CI"))
    c=PostgresConversationService(db,owner).create(owner)
    key=uuid4()
    worker="""
import os,sys
from uuid import UUID
from core.persistence.connection import PostgresDatabase
from core.persistence.conversation_service import PostgresConversationService
class Crash:
    def respond(self,c,m):
        os._exit(73)
PostgresConversationService(PostgresDatabase(os.environ['TEST_RUNTIME_DATABASE_URL']),UUID(sys.argv[1]),Crash()).send(UUID(sys.argv[2]),'crash probe',UUID(sys.argv[3]))
"""
    result=subprocess.run([sys.executable,"-c",worker,str(owner),str(c.id),str(key)],timeout=30)
    assert result.returncode==73
    class Never:
        def respond(self,c,m):
            pytest.fail("unresolved turn must not invoke provider")
    service=PostgresConversationService(PostgresDatabase(dsn),owner,Never())
    assert service.unresolved(c.id)[0]["state"]=="processing"
    assert service.unresolved(c.id)[0]["request_key"]==key
    for k in (key,uuid4()):
        with pytest.raises(RuntimeError):
            service.send(c.id,"crash probe",k)
    assert [m.content for m in service.history(c.id)]==["crash probe"]
