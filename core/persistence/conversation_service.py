"""Persist each turn before returning; never replay incomplete turns automatically."""
from uuid import uuid4
from core.conversation.models import Conversation, ConversationStatus, Message, MessageRole, ConversationReply

class PostgresConversationService:
    def __init__(self, database, owner_id, provider=None):
        self.database=database
        self.owner_id=owner_id
        self._provider=provider

    def create(self,user_id,title="New conversation"):
        if user_id!=self.owner_id:
            raise PermissionError("wrong owner")
        if not title.strip():
            raise ValueError("Conversation title must not be empty.")
        cid=uuid4()
        with self.database.transaction(self.owner_id) as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO conversations(id,owner_id,title) VALUES (%s,%s,%s)",(cid,user_id,title.strip()))
        return self.get(cid)

    def get(self,conversation_id, *, recent=False):
        with self.database.transaction(self.owner_id) as conn, conn.cursor() as cur:
            cur.execute("SELECT title,status,created_at,updated_at FROM conversations WHERE id=%s AND owner_id=%s",(conversation_id,self.owner_id))
            row=cur.fetchone()
            if row is None:
                raise KeyError("Conversation not found.")
            cur.execute("SELECT id,role,content,created_at FROM conversation_messages WHERE conversation_id=%s AND owner_id=%s "+("ORDER BY seq DESC LIMIT 21" if recent else "ORDER BY seq"),(conversation_id,self.owner_id))
            messages=[Message(MessageRole(role),content,id=mid,created_at=at) for mid,role,content,at in cur.fetchall()]
        if recent:
            messages.reverse()
        return Conversation(self.owner_id,row[0],id=conversation_id,status=ConversationStatus(row[1]),messages=messages,created_at=row[2],updated_at=row[3])

    def history(self,conversation_id):
        return self.get(conversation_id).messages

    def _insert(self,cur,cid,msg):
        cur.execute("INSERT INTO conversation_messages(id,conversation_id,owner_id,role,content,created_at) VALUES (%s,%s,%s,%s,%s,%s)",(msg.id,cid,self.owner_id,msg.role.value,msg.content,msg.created_at))

    def send(self,conversation_id,user_message,request_key=None):
        from uuid import UUID
        key=UUID(str(request_key)) if request_key is not None else uuid4()
        msg=Message(MessageRole.USER,user_message)
        turn=uuid4()
        with self.database.transaction(self.owner_id) as conn, conn.cursor() as cur:
            cur.execute("UPDATE conversations SET updated_at=clock_timestamp() WHERE id=%s AND owner_id=%s AND status='active' RETURNING id",(conversation_id,self.owner_id))
            if cur.fetchone() is None:
                raise KeyError("Active conversation not found.")
            cur.execute("""SELECT t.state,u.content,m.id,m.role,m.content,m.created_at
                FROM conversation_turns t JOIN conversation_messages u ON u.id=t.user_message_id
                JOIN conversation_messages m ON m.id=coalesce(t.reply_message_id,t.user_message_id)
                WHERE t.conversation_id=%s AND t.owner_id=%s AND t.request_key=%s""",(conversation_id,self.owner_id,key))
            row=cur.fetchone()
            if row:
                state,original,mid,role,content,at=row
                if original!=user_message:
                    raise ValueError("Idempotency key reused with different content")
                if state not in ('completed','accepted'):
                    raise RuntimeError("Turn unresolved; no automatic retry")
                return ConversationReply(conversation_id,Message(MessageRole(role),content,id=mid,created_at=at),state=='completed','completed' if state=='completed' else 'accepted_pending_provider')
            cur.execute("SELECT 1 FROM conversation_turns WHERE conversation_id=%s AND state IN ('processing','uncertain')",(conversation_id,))
            if cur.fetchone():
                raise RuntimeError("Conversation has an unresolved turn")
            self._insert(cur,conversation_id,msg)
            cur.execute("INSERT INTO conversation_turns(id,conversation_id,owner_id,request_key,user_message_id,state) VALUES (%s,%s,%s,%s,%s,%s)",(turn,conversation_id,self.owner_id,key,msg.id,'processing' if self._provider else 'accepted'))
        if self._provider is None:
            return ConversationReply(conversation_id,msg,False,"accepted_pending_provider")
        try:
            reply=Message(MessageRole.ASSISTANT,self._provider.respond(self.get(conversation_id,recent=True),msg))
            with self.database.transaction(self.owner_id) as conn, conn.cursor() as cur:
                self._insert(cur,conversation_id,reply)
                cur.execute("UPDATE conversation_turns SET state='completed',reply_message_id=%s WHERE id=%s AND state='processing' RETURNING id",(reply.id,turn))
                if cur.fetchone() is None:
                    raise RuntimeError("Turn completion conflict")
                cur.execute("UPDATE conversations SET updated_at=clock_timestamp() WHERE id=%s",(conversation_id,))
            return ConversationReply(conversation_id,reply,True,"completed")
        except Exception:
            with self.database.transaction(self.owner_id) as conn, conn.cursor() as cur:
                cur.execute("UPDATE conversation_turns SET state='uncertain' WHERE id=%s AND state='processing'",(turn,))
            raise

    def unresolved(self,conversation_id):
        with self.database.transaction(self.owner_id) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 FROM conversations WHERE id=%s AND owner_id=%s",(conversation_id,self.owner_id))
            if cur.fetchone() is None:
                raise KeyError("Conversation not found.")
            cur.execute("SELECT id,request_key,state,user_message_id,created_at FROM conversation_turns WHERE conversation_id=%s AND owner_id=%s AND state IN ('processing','uncertain') ORDER BY created_at,id",(conversation_id,self.owner_id))
            return [dict(zip(('id','request_key','state','user_message_id','created_at'),row)) for row in cur.fetchall()]

    def history_page(self,conversation_id,limit=50,before=None):
        if type(limit) is not int or not 1<=limit<=100:
            raise ValueError("Invalid page size")
        if before is not None and (type(before) is not int or before<=0):
            raise ValueError("Invalid cursor")
        with self.database.transaction(self.owner_id) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 FROM conversations WHERE id=%s AND owner_id=%s",(conversation_id,self.owner_id))
            if cur.fetchone() is None:
                raise KeyError("Conversation not found.")
            sql="SELECT seq,id,role,content,created_at FROM conversation_messages WHERE conversation_id=%s AND owner_id=%s"
            params=[conversation_id,self.owner_id]
            if before is not None:
                sql+=" AND seq<%s"
                params.append(before)
            cur.execute(sql+" ORDER BY seq DESC LIMIT %s",params+[limit+1])
            rows=cur.fetchall()
        return {"messages":[Message(MessageRole(role),content,id=mid,created_at=at) for seq,mid,role,content,at in reversed(rows[:limit])],"next_before":rows[limit-1][0] if len(rows)>limit else None}
