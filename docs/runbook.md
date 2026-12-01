# Runbook

## Local

```bash
cd backend && uv sync && uv run uvicorn app.main:app --reload
cd frontend && npm run dev
```

Si `backend/data/opportunities.json` no existe, el API carga el fixture de TED que pasa el prefiltro y la call curada de SBEP. Para regenerarlo: borrar ese archivo y reiniciar, o `uv run python -m app.jobs.seed_demo`.

El historial de organizaciones no va en ese JSON. En local: `uv run python -m app.jobs.cordis` y `uv run python -m app.jobs.ted_awards --days 365`. Escriben `backend/data/partners.json` y, las adjudicaciones, el mismo `opportunities.json`. Si cambias `track_record` en el YAML del vertical, recalcula con `uv run python -m app.jobs.track_record --all`; si no, cada ficha abierta se calcula en vivo al abrirla. El cron diario (`app.jobs.track_record`, sin `--all`) procesa los pendientes. Tras desplegar un cambio de la forma de `ending`, hay que lanzar `--all` a mano: si no, cada ficha tira del volcado de CORDIS. El frontend que lee `consortia` se despliega antes que ese backend.

## Migraciones

Se aplican **solo** con `supabase db push` desde `backend/`, con el proyecto enlazado. El MCP de Supabase sirve para leer (`execute_sql`), no para `apply_migration`: esa vía escribe la versión con timestamp (`20261113…`) y el repo usa `00NN_`, y mezclarlas dejó un historial duplicado. `supabase migration repair` solo toca la tabla de historial, no ejecuta SQL.

Comprobado el 18 nov 2026 en el proyecto `blue-tenders`: el historial va de `0001` a `0014` sin duplicados (no está la fila `20261113210143`). `0013` (`ending`) y `0014` (`projects`, `projects_total`) están aplicadas. De 110 historiales, 97 tienen `projects`. No hizo falta `migration repair` ni un `db push` de `0014`.

`0015_accounts.sql` está aplicada el 18 nov 2026 (versión `0015` en el historial, el mismo nombre que el fichero, no un timestamp). El CLI no estaba enlazado en esta máquina; el SQL es el del fichero y es idempotente. `0016_drop_account_blobs.sql` **no** está aplicada: el API que hay ahora en producción todavía lee `app_profiles`, `app_saved`, `app_alerts` y `app_suppressions`. Se aplica después de desplegar este backend y de correr `uv run python -m app.jobs.migrate_account_blobs` (el 18 nov esas tablas estaban vacías).

Volumen real (8 semanas hasta el 18 nov, por `published_at` u `opens_at`, sin adjudicaciones): una fundación en offshore-wind + green-ports ve del orden de 0–1 subvenciones nuevas por semana (dos en ocho semanas: una de puertos, una de eólica) y varias licitaciones. La decisión de no sostener el resumen solo con «nuevas» se mantiene.

## Cuentas y correo

`EMAIL_DELIVERY=off` (por defecto) construye los resúmenes y los deja en `email_outbox` con estado `held`. No salen. `outbox` es lo mismo y se revisan en `/admin/outbox` con `X-Admin-Token`. `resend` envía y exige `RESEND_API_KEY`, remitente verificado, `PUBLIC_BASE_URL` y `API_BASE_URL`.

Login público: Google. El email con código de 6 dígitos está detrás de `NEXT_PUBLIC_EMAIL_LOGIN=1`. Las alertas por correo, detrás de `NEXT_PUBLIC_EMAIL_ALERTS=1` y `email_alerts` en el API. Hasta entonces el paso 3 guarda la búsqueda sin consentimiento y lo nuevo se ve en `/updates`.

`X-Demo-User` solo con `ALLOW_DEMO_AUTH=1` y sin `SUPABASE_URL`. Con Supabase configurado la cabecera no autentica: suplantaría a cualquier usuario. El asistente sigue abierto a invitados: no actives `ASSISTANT_REQUIRES_ACCOUNT` mientras `ASSISTANT_PUBLIC` esté en falso.

`LINK_SECRET` firma las bajas y los clics. Con Supabase es obligatorio; si falta, esos enlaces responden 500 en vez de usar un secreto de desarrollo. El 18 nov 2026 el JWKS del proyecto publica una clave ES256: este API la acepta. Si el proyecto volviera al secreto HS256 legacy, todos los logins darían 401.

Para dejar una cuenta fuera de la métrica: `update user_prefs set is_internal = true where email = '…'`.

### Encender el correo (cuando haya dominio)

1. Dominio propio y registros DNS en Resend, región del dominio **eu-west-1**.
2. DPA de Resend y mecanismo de transferencia (los logs están en EE. UU.) escritos en `docs/legal/encargados.md`.
3. SMTP propio en Supabase Auth, plantilla Magic Link con `{{ .Token }}` y `{{ .ConfirmationURL }}`.
4. Redirect URLs de Auth y CORS del API con el dominio.
5. `EMAIL_DELIVERY=resend`, `NEXT_PUBLIC_EMAIL_LOGIN=1`, `NEXT_PUBLIC_EMAIL_ALERTS=1`, `email_alerts=1`.
6. En `/updates` sale el aviso para activar el correo: ese clic es el consentimiento. El primer resumen solo trae lo posterior a `last_sent_at` (la alerta nace con la marca de agua puesta). Lo `held` no se reenvía.

`ALLOW_DEMO_AUTH=1` deja usar la cabecera `X-Demo-User` sin Supabase. No lo actives en un servidor público.

## Producción prevista

- Supabase Pro en `eu-central-1`. Aplicar `backend/supabase/migrations/` en orden.
- Fly en `fra`. Dos procesos: `app` (el API) y `cron` (Supercronic). Tras el primer deploy: `fly scale count app=1 cron=1`. El proxy solo habla con `app`. No despliegues a las horas del crontab: el deploy reinicia el cron.
- Vercel, funciones en `fra1`. `NEXT_PUBLIC_API_URL` apunta al API.
- Secretos, en Fly y no en el repositorio: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `ANTHROPIC_API_KEY`, `RESEND_API_KEY`, `ADMIN_TOKEN`. Opcionales: `OPS_EMAIL` (aviso si un job falla o el volumen cae) y `HEARTBEAT_URL` (latido al terminar bien).

## Si una fuente devuelve cero

El reloj está en Fly (`backend/crontab`), una fuente por ejecución. Si una falla, las demás siguen a su hora. La marca de agua no avanza en un fallo, así que el día siguiente relee el hueco con dos días de solape. `/health` enseña la última ejecución de cada fuente. `ingest.yml` ya no tiene horario: solo se lanza a mano.

## Copias

Supabase tiene las copias del plan de pago. El JSON local es solo la demo. El asistente descarga un documento al abrir el chat y guarda el texto por página (`document_files`, `document_pages`), no el PDF. `ENRICH_DOCUMENTS=1` sigue siendo la vía de lote y hoy no persiste ese texto.

## Borrado de una cuenta

`DELETE /me` con el JWT, o con `X-Demo-User` si la demo está permitida. Borra perfil, guardados, alertas, descartes, eventos, calendario, suscripciones de edición y el usuario de Supabase Auth.
