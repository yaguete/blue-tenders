# 0012 · Cuentas de usuario y avisos

Fecha: 2026-11-18 · Estado: aceptada

## Contexto

El login era de mentira (`X-Demo-User`), la cuenta vivía en blobs jsonb con `load()`/`save()` del conjunto entero mientras `0004` creaba tablas tipadas sin usar, y las alertas se enviaban a cualquier email sin verificación, con URL de baja en localhost y con la baja en el propio GET.

## Decisión

- Login sin contraseña: Supabase Auth. Mientras no haya dominio, el login público es Google (pantalla de consentimiento en *Testing*). El email con código de 6 dígitos y enlace queda detrás de `NEXT_PUBLIC_EMAIL_LOGIN`. El backend valida el JWT en local contra el JWKS de las signing keys asimétricas (`PyJWKClient`, caché de 10 minutos). `X-Demo-User` solo con `ALLOW_DEMO_AUTH=1` y sin clave de Resend.
- FastAPI sigue siendo la única API de datos (0007). El encaje sigue siendo determinista (0006): la descripción libre no reordena la lista; va al asistente y, si hay clave, a una línea opcional del resumen.
- Cuenta en tablas tipadas con RLS activada y **sin políticas para el cliente**: permisos revocados a `anon` y `authenticated`. Solo FastAPI, con la service role, toca la cuenta.
- `organizations` + `memberships` desde el principio. Una organización por usuario: el PIC no une cuentas. Guardados, alertas y eventos son del usuario.
- Las referencias a oportunidades no llevan clave foránea en cascada. `opportunities.superseded_by` y `app.jobs.repoint_saved` mantienen el seguimiento cuando la deduplicación cambia el id.
- Sin dominio, el correo se construye y se queda en `email_outbox` (`EMAIL_DELIVERY=off`). No se pide consentimiento hasta encenderlo. Lo mismo que iría en el correo se ve en `/updates`, y el calendario suscribible lleva alarmas a 14, 7, 3 y 1 días.
- Cuando el correo esté encendido: alertas al email verificado (`consent_at`); otra dirección, con confirmación. La baja es un POST (`List-Unsubscribe` y `List-Unsubscribe-Post`). Un GET no da de baja. Reactivar borra la supresión.
- «No me interesa» y un guardado proponen candidatos del gold set (`status: proposed`). La etiqueta la pone una persona.
- Eventos de producto sin cookies. La métrica excluye `user_prefs.is_internal`.

## Consecuencias

- `FileStore` mantiene la demo local con el mismo contrato.
- `DELETE /me` borra también el usuario de Auth.
- `ASSISTANT_REQUIRES_ACCOUNT` no se activa: con `ASSISTANT_PUBLIC` en falso cerraría el chat también a quien tiene sesión.
- El registro de tratamiento gana filas (seguimiento, eventos, calendario, descartes).
