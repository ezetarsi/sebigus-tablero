-- Lectura de producción para las sesiones de Tute (Mati).
-- Pedido de Ezequiel en el chat (sala 6, #264, 14/12/2026) y confirmado en
-- SebiDev: «SSH + psql, sin secretos».
--
-- Rol `tute` (entra por peer: usuario Linux tute -> rol tute), SÓLO SELECT, con
-- transacciones read-only por defecto. Ve toda la base MENOS los secretos:
-- claves de usuarios, API keys, certificados de ARCA, tokens, ir_config_parameter.value
-- y el Control de actividad (DEV-1513: sólo Eze y Abi).
--
-- Idempotente: lo corre un cron cada noche para sumar las tablas nuevas que
-- traen los módulos y volver a sacar los secretos. Se corre como postgres:
--   psql -d odoo_prod -v ON_ERROR_STOP=1 -f /usr/local/lib/tute-lectura/permisos.sql

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tute') THEN
    CREATE ROLE tute LOGIN CONNECTION LIMIT 4;
  END IF;
END $$;

ALTER ROLE tute NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION CONNECTION LIMIT 4;
ALTER ROLE tute SET default_transaction_read_only = on;
ALTER ROLE tute SET statement_timeout = '120s';
ALTER ROLE tute SET idle_in_transaction_session_timeout = '5min';

GRANT CONNECT ON DATABASE odoo_prod TO tute;
GRANT USAGE ON SCHEMA public TO tute;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO tute;

DO $$
DECLARE
  -- Tablas enteras afuera.
  tablas_ocultas text[] := ARRAY[
    'res_users_apikeys', 'auth_totp_device', 'auth_totp_wizard',
    'arca_token', 'certificate_key',
    'res_config_settings', 'change_password_own', 'change_password_user',
    'control_actividad_evento', 'control_actividad_tramo'
  ];
  -- Columnas afuera: tabla.columna.
  columnas_ocultas text[] := ARRAY[
    'res_users.password', 'res_users.totp_secret',
    'certificate_certificate.pkcs12_password',
    'ir_config_parameter.value',
    'ir_attachment.db_datas', 'ir_attachment.access_token',
    'ir_mail_server.smtp_pass', 'ir_mail_server.smtp_ssl_private_key',
    'ir_mail_server.google_gmail_access_token', 'ir_mail_server.google_gmail_refresh_token',
    'ir_mail_server.microsoft_outlook_access_token', 'ir_mail_server.microsoft_outlook_refresh_token',
    'fetchmail_server.password',
    'fetchmail_server.google_gmail_access_token', 'fetchmail_server.google_gmail_refresh_token',
    'fetchmail_server.microsoft_outlook_access_token', 'fetchmail_server.microsoft_outlook_refresh_token',
    'iap_account.account_token',
    'wa_account.app_secret', 'wa_account.access_token', 'wa_account.verify_token',
    'calendar_provider_config.cal_client_secret',
    'calendar_provider_config.microsoft_outlook_client_secret',
    'mail_ice_server.credential',
    'website.google_maps_api_key', 'website.plausible_shared_key',
    'res_company.attendance_kiosk_key',
    'ai_pending_action.token',
    'account_move.access_token', 'account_journal.access_token',
    'sale_order.access_token', 'purchase_order.access_token',
    'calendar_event.access_token', 'calendar_attendee.access_token',
    'mail_guest.access_token', 'rating_rating.access_token',
    'spreadsheet_dashboard_share.access_token', 'website_visitor.access_token'
  ];
  t text;
  tabla text;
  ocultas text[];
  visibles text;
BEGIN
  FOREACH t IN ARRAY tablas_ocultas LOOP
    IF to_regclass('public.' || t) IS NOT NULL THEN
      EXECUTE format('REVOKE ALL ON public.%I FROM tute', t);
      -- y cualquier permiso por columna que haya quedado de antes
      SELECT string_agg(format('%I', column_name), ', ') INTO visibles
        FROM information_schema.columns
       WHERE table_schema = 'public' AND table_name = t;
      EXECUTE format('REVOKE ALL (%s) ON public.%I FROM tute', visibles, t);
    END IF;
  END LOOP;

  FOR tabla IN
    SELECT DISTINCT split_part(c, '.', 1) FROM unnest(columnas_ocultas) AS c
  LOOP
    IF to_regclass('public.' || tabla) IS NULL THEN
      CONTINUE;
    END IF;
    SELECT array_agg(split_part(c, '.', 2)) INTO ocultas
      FROM unnest(columnas_ocultas) AS c WHERE split_part(c, '.', 1) = tabla;
    SELECT string_agg(format('%I', column_name), ', ' ORDER BY ordinal_position)
      INTO visibles
      FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = tabla
       AND column_name <> ALL (ocultas);
    -- Se saca el SELECT de tabla y se da por columna, salvo las ocultas.
    EXECUTE format('REVOKE ALL ON public.%I FROM tute', tabla);
    EXECUTE format('REVOKE ALL (%s) ON public.%I FROM tute',
      (SELECT string_agg(format('%I', column_name), ', ')
         FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = tabla
          AND column_name = ANY (ocultas)), tabla);
    IF visibles IS NOT NULL THEN
      EXECUTE format('GRANT SELECT (%s) ON public.%I TO tute', visibles, tabla);
    END IF;
  END LOOP;
END $$;
