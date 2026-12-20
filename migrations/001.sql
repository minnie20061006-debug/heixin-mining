CREATE TABLE IF NOT EXISTS heixin_schema (version integer PRIMARY KEY, applied_at timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS heixin_guilds (guild_id text PRIMARY KEY, settings jsonb NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS heixin_players (guild_id text REFERENCES heixin_guilds(guild_id), user_id text, state jsonb NOT NULL, PRIMARY KEY(guild_id,user_id));
CREATE TABLE IF NOT EXISTS heixin_operations (guild_id text REFERENCES heixin_guilds(guild_id), op_id text, user_id text, action text, result text, created_at timestamptz DEFAULT now(), PRIMARY KEY(guild_id,op_id));
CREATE TABLE IF NOT EXISTS heixin_outbox (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, guild_id text REFERENCES heixin_guilds(guild_id), user_id text, kind text, body text, created_at timestamptz DEFAULT now(), delivered_at timestamptz, attempts integer DEFAULT 0);
CREATE TABLE IF NOT EXISTS heixin_items (item_id text PRIMARY KEY, definition jsonb NOT NULL);
INSERT INTO heixin_schema(version) VALUES (1) ON CONFLICT DO NOTHING;
