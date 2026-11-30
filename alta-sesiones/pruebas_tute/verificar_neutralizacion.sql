-- Verificación de la neutralización de tute_test. Cada fila trae lo esperado al lado.
-- La última línea es "FALLAS=<n>": crear.sh no da la copia por buena si n > 0.
\pset footer off
CREATE TEMP VIEW chk AS
  SELECT 'base' AS chequeo, current_database() AS valor, 'tute_test' AS esperado,
         current_database() = 'tute_test' AS ok
  UNION ALL
  SELECT 'database.is_neutralized',
         coalesce((SELECT value FROM ir_config_parameter WHERE key = 'database.is_neutralized'), '(no hay)'),
         'true', coalesce((SELECT value FROM ir_config_parameter WHERE key = 'database.is_neutralized') = 'true', false)
  UNION ALL
  SELECT 'DigiP: clave y URLs', (SELECT count(*)::text FROM ir_config_parameter
          WHERE key IN ('digipwms.key', 'digipwms.url', 'digipwms-v2.url')), '0',
         (SELECT count(*) FROM ir_config_parameter WHERE key IN ('digipwms.key', 'digipwms.url', 'digipwms-v2.url')) = 0
  UNION ALL
  SELECT 'DigiP: URLs de stock_wms en off',
         (SELECT count(*)::text FROM ir_config_parameter WHERE key LIKE 'digipwms.url\_%' AND value = 'off'), '3',
         (SELECT count(*) FROM ir_config_parameter WHERE key LIKE 'digipwms.url\_%' AND value = 'off') = 3
  UNION ALL
  SELECT 'ARCA: ambiente', (SELECT string_agg(DISTINCT coalesce(arca_environment, 'NULL'), ',') FROM res_company), 'off',
         coalesce((SELECT bool_and(arca_environment = 'off') FROM res_company), false)
  UNION ALL
  SELECT 'ARCA: tickets WSAA', (SELECT count(*)::text FROM arca_token), '0', (SELECT count(*) FROM arca_token) = 0
  UNION ALL
  SELECT 'crons activos', (SELECT count(*)::text FROM ir_cron WHERE active), '0', (SELECT count(*) FROM ir_cron WHERE active) = 0
  UNION ALL
  SELECT 'servidores de correo activos sin dummy',
         (SELECT count(*)::text FROM ir_mail_server WHERE active AND smtp_host NOT LIKE 'invalid%'), '0',
         (SELECT count(*) FROM ir_mail_server WHERE active AND smtp_host NOT LIKE 'invalid%') = 0
  UNION ALL
  SELECT 'cola de correo pendiente', (SELECT count(*)::text FROM mail_mail WHERE state IN ('outgoing', 'exception')), '0',
         (SELECT count(*) FROM mail_mail WHERE state IN ('outgoing', 'exception')) = 0
  UNION ALL
  SELECT 'mail.mail.force.send.limit',
         coalesce((SELECT value FROM ir_config_parameter WHERE key = 'mail.mail.force.send.limit'), '(no hay)'), '0',
         coalesce((SELECT value FROM ir_config_parameter WHERE key = 'mail.mail.force.send.limit') = '0', false)
  UNION ALL
  SELECT 'WhatsApp: cuentas activas', (SELECT count(*)::text FROM wa_account WHERE active), '0',
         (SELECT count(*) FROM wa_account WHERE active) = 0
  UNION ALL
  SELECT 'claves sueltas (Anthropic, catálogo, VIES, shop gate, portal RRHH, Sheets)',
         (SELECT count(*)::text FROM ir_config_parameter WHERE key IN (
            'web_ai_assistant_backend.api_key', 'catalogo.aviso_borrado_clave', 'iap_vies.client_token',
            'iap_vies.client_identifier', 'web_enhancement.shop_gate_password', 'hr_enhancement.portal_seb_password',
            'stock_enhancement2.sheet_spreadsheet_id', 'wms_enhancement.wms_sheet_spreadsheet_id')), '0',
         (SELECT count(*) FROM ir_config_parameter WHERE key IN (
            'web_ai_assistant_backend.api_key', 'catalogo.aviso_borrado_clave', 'iap_vies.client_token',
            'iap_vies.client_identifier', 'web_enhancement.shop_gate_password', 'hr_enhancement.portal_seb_password',
            'stock_enhancement2.sheet_spreadsheet_id', 'wms_enhancement.wms_sheet_spreadsheet_id')) = 0
  UNION ALL
  SELECT 'contabilización automática pendiente', (SELECT count(*)::text FROM account_move WHERE auto_post <> 'no'), '0',
         (SELECT count(*) FROM account_move WHERE auto_post <> 'no') = 0
  UNION ALL
  SELECT 'API keys de usuarios', (SELECT count(*)::text FROM res_users_apikeys), '0', (SELECT count(*) FROM res_users_apikeys) = 0
  UNION ALL
  SELECT 'web.base.url', (SELECT value FROM ir_config_parameter WHERE key = 'web.base.url'), 'http://192.168.30.85:8091',
         coalesce((SELECT value FROM ir_config_parameter WHERE key = 'web.base.url') = 'http://192.168.30.85:8091', false);

SELECT * FROM chk;

-- Para el registro: versión copiada, volumen, y claves con pinta de secreto que quedaron (sólo nombres).
SELECT 'wms_enhancement ' || latest_version AS version FROM ir_module_module WHERE name = 'wms_enhancement';
SELECT count(*) AS tareas_wms, max(create_date) AS ultima FROM wms_task;
SELECT string_agg(key, ', ' ORDER BY key) AS claves_con_pinta_de_secreto
  FROM ir_config_parameter
 WHERE key ~* '(key|token|secret|password|passwd|clave|url|endpoint|webhook)'
   AND key NOT IN ('web.base.url', 'web.base.url.freeze', 'database.secret');

SELECT 'FALLAS=' || count(*) FROM chk WHERE ok IS NOT TRUE;
