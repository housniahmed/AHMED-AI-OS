ALTER TABLE conversation_messages ADD UNIQUE(id,conversation_id,owner_id);
ALTER TABLE conversation_turns ADD FOREIGN KEY(user_message_id,conversation_id,owner_id) REFERENCES conversation_messages(id,conversation_id,owner_id);
ALTER TABLE conversation_turns ADD FOREIGN KEY(reply_message_id,conversation_id,owner_id) REFERENCES conversation_messages(id,conversation_id,owner_id);
CREATE FUNCTION enforce_turn_transition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.state NOT IN ('processing','accepted') OR NEW.reply_message_id IS NOT NULL THEN
   RAISE EXCEPTION 'invalid initial turn';
  END IF;
 ELSE
  IF (NEW.id,NEW.conversation_id,NEW.owner_id,NEW.request_key,NEW.user_message_id,NEW.created_at) IS DISTINCT FROM (OLD.id,OLD.conversation_id,OLD.owner_id,OLD.request_key,OLD.user_message_id,OLD.created_at)
   OR OLD.state <> 'processing' OR NEW.state NOT IN ('completed','uncertain') THEN
   RAISE EXCEPTION 'invalid turn transition';
  END IF;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM conversation_messages WHERE id=NEW.user_message_id AND conversation_id=NEW.conversation_id AND owner_id=NEW.owner_id AND role='user') THEN
  RAISE EXCEPTION 'invalid user message';
 END IF;
 IF NEW.reply_message_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM conversation_messages WHERE id=NEW.reply_message_id AND conversation_id=NEW.conversation_id AND owner_id=NEW.owner_id AND role='assistant') THEN
  RAISE EXCEPTION 'invalid reply message';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER turn_transition BEFORE INSERT OR UPDATE ON conversation_turns FOR EACH ROW EXECUTE FUNCTION enforce_turn_transition();
