# Registro de actividades de tratamiento

Borrador operativo. No es un documento firmado ni un asesoramiento jurídico.

Responsable: el titular del proyecto blue-tender (pendiente de razón social y contacto).

| Tratamiento | Datos | Base | Conservación | Encargados |
|---|---|---|---|---|
| Cuenta | Email verificado por Google o, cuando el correo esté encendido, por código de un solo uso; identificador de Supabase Auth; fecha de alta | Ejecución del servicio pedido al crear la cuenta | Hasta que se borra la cuenta | Supabase |
| Perfil de organización | Nombre o PIC, tipo, país, subsectores, cuencas, tamaño, TRL, rol, descripción breve. El prefill de CORDIS solo se guarda si la persona confirma que es su organización | Interés legítimo del propio usuario en el encaje; lo da él | Igual que la cuenta | Supabase, Fly |
| Alertas | Email, filtros, cadencia, marca de agua, token de baja, consentimiento con fecha (`consent_at`; confirmación aparte si el email no es el de la cuenta). Hasta encender el correo no hay consentimiento ni envío | Consentimiento | Hasta la baja | Resend (solo con el correo encendido), Supabase |
| Seguimiento de convocatorias | Estado, nota, visto y foto de los campos al abrir la ficha | Ejecución del servicio | Hasta el borrado de la cuenta | Supabase, Fly |
| Eventos de producto | Tipo (registro, perfil, guardado, estado, clic, baja, descarte, resumen), convocatoria, fecha. Sin cookies ni identificador cruzado | Interés legítimo, agregado | 12 meses | Supabase |
| Calendario personal | Token revocable de la URL ICS | Ejecución del servicio | Hasta el borrado de la cuenta | Supabase, Fly |
| Descartes con motivo | Motivo corto, sin datos de contacto. Alimenta candidatos del conjunto de etiquetas; una persona confirma | Interés legítimo del servicio | Hasta el borrado de la cuenta | Supabase |
| Asistente | Preguntas, respuestas y ficheros que sube el usuario (solo el texto, 24 h). La descripción del perfil puede ir en el contexto si la persona pregunta por su encaje; no se envía hasta el contrato de encargo | Servicio pedido. No abierto a usuarios reales hasta el DPA | Mensajes: 12 meses o hasta el borrado. Subidas: 24 h | Anthropic (fuera del EEE; cláusulas tipo), Supabase |
| Analítica | Sin cookies, sin identificador cruzado, si se activa | Interés legítimo mínimo | Agregados | Por decidir; hoy no hay proveedor |

No hay decisiones automatizadas con efecto jurídico. El encaje y el asistente son orientativos y la interfaz lo dice.

Derechos: exportación `GET /me/export` y borrado `DELETE /me` con el JWT del usuario.

Las convocatorias y los socios de CORDIS son información pública de organizaciones, no un fichero de personas. La ingesta de BDNS descarta concesiones cuyo beneficiario parezca una persona física (sin razón social de organización). El inicio de sesión con Google entrega el email y el nombre de esa cuenta a Supabase Auth; no se piden otros datos de la persona. Lo inferido de CORDIS es de la organización, no de personas, y no se guarda sin confirmación.
