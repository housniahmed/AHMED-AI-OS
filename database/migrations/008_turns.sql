CREATE TABLE conversation_turns (
 id uuid PRIMARY KEY,
 conversation_id uuid NOT NULL,
 owner_id uuid NOT NULL,
 request_key uuid NOT NULL,
 user_message_id uuid NOT NULL UNIQUE REFERENCES conversation_messages(id),
 reply_message_id uuid UNIQUE REFERENCES conversation_messages(id),
 state text NOT NULL CHECK(state IN ('processing','completed','accepted','uncertain')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(conversation_id,request_key),
 FOREIGN KEY(conversation_id,owner_id) REFERENCES conversations(id,owner_id),
 CHECK ((state='completed')=(reply_message_id IS NOT NULL))
);
CREATE UNIQUE INDEX one_active_turn ON conversation_turns(conversation_id) WHERE state IN ('processing','uncertain');
ALTER TABLE conversation_turns ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation_turns FORCE ROW LEVEL SECURITY;
CREATE POLICY owner_scope ON conversation_turns USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid) WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid);
