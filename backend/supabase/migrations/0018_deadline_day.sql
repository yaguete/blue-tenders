-- El día del plazo, aparte del instante. Una fecha sin hora guardada en UTC
-- pierde un día si se lee el componente de fecha del timestamptz.
-- deadline_has_time nulo: fila anterior a esta migración; el backfill lo rellena.

alter table opportunities add column if not exists deadline_day date;
alter table opportunities add column if not exists deadline_has_time boolean;

-- Una alerta con open y closing_soon quería decir «todas las abiertas».
-- Se quita solo closing_soon: upcoming, si estaba, se queda.
update saved_searches
set filters = jsonb_set(filters, '{deadline}', (filters->'deadline') - 'closing_soon')
where filters ? 'deadline'
  and filters->'deadline' ? 'closing_soon';
