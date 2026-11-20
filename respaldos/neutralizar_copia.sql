-- Neutralización COMPLEMENTARIA de una copia de producción en testing.
--
-- Adaptado del que usa wms_staging (C:\wms\staging\sql\neutralizar_complemento.sql),
-- que salió de la auditoría de los 44 módulos de ettt. Corre ANTES de
-- `odoo-bin neutralize`, que aplica los data/neutralize.sql de los módulos
-- (ARCA, DigiP, Google Sheets, Anthropic, WhatsApp, portal RRHH + los del core:
-- correo, crons, webhooks). Acá va sólo lo que ningún módulo cubre.
--
-- Por qué importa: una copia sin neutralizar que alguien navega pide CAE a AFIP
-- de verdad al confirmar una factura, marca remitos en el WMS del depósito
-- tercerizado y manda mails a clientes reales. Y el ticket WSAA viaja DENTRO
-- del dump: si la copia pide uno, PRODUCCIÓN puede quedarse sin poder facturar
-- hasta que venza.
\set ON_ERROR_STOP 1
BEGIN;

-- Guardia dura: esto JAMÁS corre sobre una base de verdad. El nombre de la copia
-- lo pone el worker y siempre empieza con odoo_copia.
DO $guardia$ BEGIN
  IF current_database() IN ('odoo_prod', 'odoo_test', 'odoo_devi')
     OR current_database() NOT LIKE 'odoo\_copia%' THEN
    RAISE EXCEPTION 'neutralizar_copia.sql sólo corre sobre una copia (odoo_copia*), y corrió sobre %',
      current_database();
  END IF;
END $guardia$;

-- 1. Avisos al catálogo de PRODUCCIÓN: tres modelos le postean a
--    http://127.0.0.1:8095 por defecto y ningún neutralize.sql los toca. En
--    testing ese puerto ES el catálogo de testing, así que además de sacar la
--    clave conviene saber que el aviso saldría igual.
DELETE FROM ir_config_parameter WHERE key = 'catalogo.aviso_borrado_clave';

-- 2. Credenciales sueltas que no cubre ningún módulo.
DELETE FROM ir_config_parameter
 WHERE key IN ('iap_vies.client_token', 'iap_vies.client_identifier',
               'web_enhancement.shop_gate_password');

-- 2b. Planillas de Google de stock_enhancement2: su neutralize.sql NO corre
--     porque el módulo está desinstalado en prod, pero wms_enhancement sigue
--     leyendo estas claves. Sin esto, la copia conserva los ids de la planilla
--     viva de ruteo.
DELETE FROM ir_config_parameter
 WHERE key IN ('stock_enhancement2.sheet_enable', 'stock_enhancement2.sheet_spreadsheet_id',
               'stock_enhancement2.sheet_gid');

-- 3. Identidad propia: que ningún token firmado (sesiones, links de portal,
--    HMAC) sea intercambiable entre la copia y producción.
UPDATE ir_config_parameter SET value = gen_random_uuid()::text
 WHERE key IN ('database.secret', 'database.uuid');
DELETE FROM ir_config_parameter WHERE key = 'database.enterprise_code';

-- 4. URL propia y clavada (la instancia de la copia escucha en el 8169).
UPDATE ir_config_parameter SET value = 'http://192.168.30.85:8169' WHERE key = 'web.base.url';
INSERT INTO ir_config_parameter (key, value, create_date, write_date)
     VALUES ('web.base.url.freeze', 'True', now(), now())
ON CONFLICT (key) DO UPDATE SET value = 'True', write_date = now();

-- 5. Correo: message_post() y force_send=True mandan en el acto, sin cron.
INSERT INTO ir_config_parameter (key, value, create_date, write_date)
     VALUES ('mail.mail.force.send.limit', '0', now(), now())
ON CONFLICT (key) DO UPDATE SET value = '0', write_date = now();
UPDATE mail_mail SET state = 'cancel' WHERE state IN ('outgoing', 'exception');
DO $fetch$ BEGIN
  IF to_regclass('fetchmail_server') IS NOT NULL THEN
    UPDATE fetchmail_server SET active = false;
  END IF;
END $fetch$;

-- 6. Contabilización automática de borradores (cron del core
--    _autopost_draft_entries): se dispara sin nadie logueado.
UPDATE account_move SET auto_post = 'no' WHERE auto_post IS DISTINCT FROM 'no';

-- 7. Todos los crons apagados (además, el .conf de la copia va con
--    max_cron_threads = 0).
UPDATE ir_cron SET active = false WHERE active;

-- 8. API keys de usuarios: no viajan a la copia.
DELETE FROM res_users_apikeys;

-- 9. Contraseñas: la copia trae los hashes de producción. Se anulan todas; el
--    worker le pone una nueva al admin y la deja en la ficha de la copia en el
--    tablero. Así nadie entra a la copia con su contraseña de verdad ni se
--    lleva los hashes de todos en un dump de testing.
UPDATE res_users SET password = NULL WHERE coalesce(password, '') <> '';

COMMIT;
