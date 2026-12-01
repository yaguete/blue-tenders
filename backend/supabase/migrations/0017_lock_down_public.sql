-- Antes de que la anon key viaje en el front: nadie que no sea FastAPI
-- lee el esquema public. La service role no se toca.

revoke all on all tables in schema public from anon, authenticated;
alter default privileges in schema public revoke all on tables from anon, authenticated;

alter table saved_opportunities add column if not exists reminder_deadline timestamptz;
