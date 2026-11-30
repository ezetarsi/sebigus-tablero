-- Neutralización COMPLEMENTARIA de tute_test, el Odoo de pruebas de Tute (8091), copia de odoo_test.
-- Corre ANTES de `odoo-bin neutralize`, que aplica los data/neutralize.sql de los módulos
-- (ARCA, DigiP, Google Sheets, Anthropic, WhatsApp, portal RRHH + los del core: correo, crons,
-- webhooks). Acá va sólo lo que ningún módulo cubre. Todo dentro de una transacción.
\set ON_ERROR_STOP 1
BEGIN;

-- Guardia: esto JAMÁS corre sobre otra base.
DO $$ BEGIN
  IF current_database() <> 'tute_test' THEN
    RAISE EXCEPTION 'neutralizar_complemento.sql corrió sobre % y sólo puede correr sobre tute_test', current_database();
  END IF;
END $$;

-- 1. Avisos al catálogo de PRODUCCIÓN: tres modelos le postean a http://127.0.0.1:8095 por
--    defecto (sucursal_cliente.py:28, sale_order_aviso_catalogo.py:24,
--    precio_pedido_a_factura.py:50) y ningún neutralize.sql los toca. El aislamiento de red
--    los frena; sin la clave, además, el catálogo los rechazaría.
DELETE FROM ir_config_parameter WHERE key = 'catalogo.aviso_borrado_clave';

-- 2. Credenciales sueltas que no cubre ningún módulo.
DELETE FROM ir_config_parameter
 WHERE key IN ('iap_vies.client_token', 'iap_vies.client_identifier',
               'web_enhancement.shop_gate_password');

-- 2b. Planillas de Google de stock_enhancement2: su neutralize.sql NO corre porque el módulo
--     está desinstalado en prod, pero wms_enhancement sigue leyendo estas claves (lo dice el
--     propio script). Sin esto, la copia conserva los ids de la planilla viva de ruteo.
DELETE FROM ir_config_parameter
 WHERE key IN ('stock_enhancement2.sheet_enable', 'stock_enhancement2.sheet_spreadsheet_id',
               'stock_enhancement2.sheet_gid');

-- 3. Identidad propia: que ningún token firmado (sesiones, links de portal, HMAC) sea
--    intercambiable entre la copia y producción.
UPDATE ir_config_parameter SET value = gen_random_uuid()::text
 WHERE key IN ('database.secret', 'database.uuid');
DELETE FROM ir_config_parameter WHERE key = 'database.enterprise_code';

-- 4. URL propia y clavada.
UPDATE ir_config_parameter SET value = 'http://192.168.30.85:8091' WHERE key = 'web.base.url';
INSERT INTO ir_config_parameter (key, value, create_date, write_date)
     VALUES ('web.base.url.freeze', 'True', now(), now())
ON CONFLICT (key) DO UPDATE SET value = 'True', write_date = now();

-- 5. Correo: message_post() y force_send=True mandan en el acto, sin cron.
INSERT INTO ir_config_parameter (key, value, create_date, write_date)
     VALUES ('mail.mail.force.send.limit', '0', now(), now())
ON CONFLICT (key) DO UPDATE SET value = '0', write_date = now();
UPDATE mail_mail SET state = 'cancel' WHERE state IN ('outgoing', 'exception');
DO $$ BEGIN
  IF to_regclass('fetchmail_server') IS NOT NULL THEN
    UPDATE fetchmail_server SET active = false;
  END IF;
END $$;

-- 6. Contabilización automática de borradores (cron del core _autopost_draft_entries).
UPDATE account_move SET auto_post = 'no' WHERE auto_post IS DISTINCT FROM 'no';

-- 7. Todos los crons apagados (además, el .conf corre con max_cron_threads = 0).
UPDATE ir_cron SET active = false WHERE active;

-- 8. API keys de usuarios: no viajan a la copia.
DELETE FROM res_users_apikeys;

-- 9. Las contraseñas quedan como en odoo_test: esta copia no está publicada (sólo la red de la oficina),
--    y Tute entra con su usuario de siempre.

COMMIT;
