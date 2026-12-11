/* SebiDev — SPA del tablero de tickets. Vanilla, sin build. */
(function () {
  "use strict";

  const $ = (sel, raiz) => (raiz || document).querySelector(sel);
  const $$ = (sel, raiz) => Array.from((raiz || document).querySelectorAll(sel));
  const G = window.Graficos;
  const F = window.Fmt;

  const estado = {
    usuario: null,
    dias: 30,
    filtros: { q: "", tipo: "", agente: "", proyecto: "", estado: "", solo_raiz: false, desde: "", orden: "" },
    modoTickets: "kanban",
    filtroAprob: "pendiente",
    meta: { proyectos: [], categorias: [], agentes: [] },
    timer: null,
    gen: 0,        // generación de vista: invalida respuestas tardías
    cargaSeq: 0,   // ordena respuestas de cargarTickets
    ultimoTablero: null,   // JSON del último stats pintado (evita re-animar sin cambios)
    ultimoTickets: null,
    ultimoAprobaciones: null,
    ultimoServidor: null,
    horasServidor: 6,
    hostSel: (() => { try { return localStorage.getItem("sebidev.host") || ""; } catch (e) { return ""; } })(),
    agentesCache: [],
    fuente: null,          // EventSource de /api/vivo
    ticketActual: null,    // {codigo, root} del detalle abierto, para refrescos dirigidos
    notificaciones: null,
    // Ráfaga del canal en vivo pendiente de consumir. Vive acá y no adentro de
    // conectarVivo porque si llega con la pestaña oculta o con un modal abierto
    // NO se descarta: queda esperando a que se pueda repintar.
    temasPendientes: new Set(),
    raicesPendientes: new Set(),
    reintentoVivo: null,   // timeout de reconexión del SSE
    esperaVivo: 3000,      // backoff de reconexión (3 s → 30 s)
    vivoCaido: false,      // hubo que reconectar: al volver hay que recuperar
  };

  // "abierto" interno se MUESTRA como "Pendiente" (pedido del usuario 2026-08-17)
  const NOMBRE_ESTADO = {
    abierto: "Pendiente", en_progreso: "En progreso",
    en_espera: "En espera", cerrado: "Cerrado",
  };
  const NOMBRE_EVENTO = {
    creado: "🌱", intento: "🔁", estado: "🔀", error: "⚠️", derivado: "🌿",
    cerrado: "✅", reabierto: "♻️", deploy: "🚀", comentario: "💬", espera: "⏸️",
  };

  // ------------------------------------------------------------------- API

  async function api(ruta, opciones) {
    opciones = opciones || {};
    if (opciones.json !== undefined) {
      opciones.body = JSON.stringify(opciones.json);
      opciones.headers = Object.assign({ "Content-Type": "application/json" }, opciones.headers);
      delete opciones.json;
    }
    const resp = await fetch(ruta, opciones);
    if (resp.status === 401 && !ruta.startsWith("/api/auth/")) {
      mostrarLogin();
      throw new Error("Sesión vencida");
    }
    let datos = null;
    try { datos = await resp.json(); } catch (e) { /* respuestas vacías */ }
    if (!resp.ok) {
      const mensaje = (datos && (datos.detail || datos.mensaje)) || `Error ${resp.status}`;
      throw new Error(typeof mensaje === "string" ? mensaje : JSON.stringify(mensaje));
    }
    return datos;
  }

  // -------------------------------------------------------------- helpers

  function esc(texto) {
    return String(texto == null ? "" : texto)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  // El tablero sella hora de pared ARGENTINA (string sin zona). Se ancla acá,
  // en un solo lugar, con la base de zonas DEL NAVEGADOR: nada de "-03" escrito
  // a mano. Antes se parseaba como hora local del navegador — funcionaba de
  // casualidad mientras el server y el navegador compartían zona, y se rompió
  // el 01/09 con la mudanza a Azure (UTC): todo se veía 3 h en el futuro.
  const TZ_AR = "America/Argentina/Buenos_Aires";

  function aDate(ts) {
    const comoUTC = new Date(String(ts).replace(" ", "T") + "Z");
    if (isNaN(comoUTC.getTime())) return comoUTC;
    const enAR = new Date(comoUTC.toLocaleString("sv-SE", { timeZone: TZ_AR })
                          .replace(" ", "T") + "Z");
    return new Date(2 * comoUTC.getTime() - enAR.getTime());
  }

  function fecha(ts) {
    if (!ts) return "—";
    const d = aDate(ts), z = { timeZone: TZ_AR };
    return d.toLocaleDateString("es-AR", { ...z, day: "2-digit", month: "2-digit" }) + " " +
      d.toLocaleTimeString("es-AR", { ...z, hour: "2-digit", minute: "2-digit" });
  }

  function hace(ts) {
    if (!ts) return "";
    const seg = (Date.now() - aDate(ts).getTime()) / 1000;
    // Un sello adelantado NO se disfraza de "recién": eso fue exactamente lo
    // que escondió el desfase de la mudanza durante dos días.
    if (seg < -600) return "en el futuro";
    if (seg < 90) return "recién";
    if (seg < 3600) return `hace ${Math.round(seg / 60)} min`;
    if (seg < 86400) return `hace ${Math.round(seg / 3600)} h`;
    return `hace ${Math.round(seg / 86400)} d`;
  }

  function aviso(texto, tipo) {
    const nodo = document.createElement("div");
    nodo.className = "aviso " + (tipo || "");
    nodo.textContent = texto;
    $("#avisos").appendChild(nodo);
    // Los «ok» se van rápido; los errores quedan más, que hay que leerlos.
    setTimeout(() => {
      nodo.style.transition = "opacity .4s";
      nodo.style.opacity = 0;
      setTimeout(() => nodo.remove(), 450);
    }, tipo === "error" ? 3600 : 2200);
  }

  // Anti doble-submit: deshabilita el botón mientras el request está en vuelo.
  // Aprobar y rechazar es de Ezequiel y de nadie más (el server lo exige con
  // auth.requerir_admin; acá se esconden los botones para no ofrecer un 403).
  function esAdmin() {
    return (estado.usuario && estado.usuario.rol) === "admin";
  }

  async function unaVez(boton, fn) {
    if (!boton || boton.disabled) return;
    boton.disabled = true;
    try { await fn(); } finally { boton.disabled = false; }
  }

  function botonSubmit(form) {
    return form.querySelector('button[type="submit"]');
  }

  // navigator.clipboard no existe en un origen http de LAN, y execCommand("copy")
  // puede devolver false en navegadores modernos (ERR-0076: el aviso decía
  // "Copiado" sin verificar). Cadena real: clipboard → execCommand VERIFICADO →
  // seleccionar el nodo visible para que Ctrl+C funcione siempre.
  async function copiar(texto, nodoVisible) {
    if (navigator.clipboard) {
      try {
        await navigator.clipboard.writeText(texto);
        aviso("Copiado", "ok");
        return;
      } catch (e) { /* sigue la cadena */ }
    }
    let anduvo = false;
    try {
      const ta = document.createElement("textarea");
      ta.value = texto;
      ta.style.cssText = "position:fixed; top:0; left:0; width:2em; height:2em; opacity:0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      anduvo = document.execCommand("copy");
      ta.remove();
    } catch (e) {
      anduvo = false;
    }
    if (anduvo) {
      aviso("Copiado", "ok");
      return;
    }
    if (nodoVisible) {
      const rango = document.createRange();
      rango.selectNodeContents(nodoVisible);
      const seleccion = getSelection();
      seleccion.removeAllRanges();
      seleccion.addRange(rango);
      aviso("El navegador no deja copiar por HTTP: quedó seleccionado — apretá Ctrl+C", "error");
    } else {
      window.prompt("Copialo con Ctrl+C:", texto);
    }
  }

  function abrirModal(html) {
    const fondo = $("#modal-fondo");
    $("#modal").innerHTML = html;
    fondo.hidden = false;
    return $("#modal");
  }

  function cerrarModal() {
    $("#modal-fondo").hidden = true;
    $("#modal").innerHTML = "";
    consumirPendientes();  // mientras el modal estuvo abierto los avisos se acumularon
  }

  // ¿El usuario está escribiendo algo que un repintado silencioso le borraría?
  // Cubre dos casos: el foco parado en un campo con texto, y el comentario de una
  // aprobación ya tipeado aunque haya perdido el foco (ahí un repintado no solo
  // borra el texto: manda el veredicto equivocado al agente).
  function hayEdicionEnCurso() {
    const zona = $("#vista");
    const foco = document.activeElement;
    if (foco && zona.contains(foco) && /^(INPUT|TEXTAREA)$/.test(foco.tagName)
        && String(foco.value || "").trim()) return true;
    // El motivo del rechazo aunque NO esté enfocado: ahora la barra de decisión
    // flota mientras se lee el diff, así que lo normal es escribirlo, soltarlo
    // para seguir mirando y volver. Un repintado silencioso en el medio se lo
    // llevaba puesto.
    const motivo = $("#rev-motivo");
    if (motivo && motivo.value.trim()) return true;
    // Y la selección de commits a medio hacer. Pasó al probarlo: destildás el
    // commit que no querés, seguís leyendo el diff, y el repintado de los 45
    // segundos te devuelve todo tildado sin que lo veas.
    if ([...zona.querySelectorAll(".rev-tilde")].some((x) => !x.checked)) return true;
    return [...zona.querySelectorAll("[data-comentario]")].some((i) => i.value.trim());
  }

  $("#modal-fondo").addEventListener("click", (ev) => {
    if (ev.target.id === "modal-fondo") cerrarModal();
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") cerrarModal();
  });

  const claseTipo = (tipo) => tipo === "error" ? "err" : tipo === "research" ? "res" : "dev";
  const badgeTipo = (t) => `<span class="badge ${claseTipo(t)}">${t === "error" ? "ERR" : t === "research" ? "RES" : "DEV"}</span>`;
  const badgeCodigo = (t) => `<span class="badge ${claseTipo(t.tipo)} mono">${esc(t.codigo)}</span>`;
  const pastillaEstado = (e) => `<span class="pastilla ${esc(e)}">${NOMBRE_ESTADO[e] || esc(e)}</span>`;
  const urgenciaHtml = (t) =>
    `<span class="urgencia ${esc(t.urgencia)}" title="Urgencia ${esc(t.urgencia)}${t.urgencia_auto ? " (auto)" : ""}">` +
    `<span class="punto"></span>${esc(t.urgencia)}${t.urgencia_auto ? " ⚡" : ""}</span>`;

  function chipAgente(t) {
    const nombre = t.agente_nombre || (t.agente && t.agente.nombre);
    if (!nombre) return "";
    const emoji = t.agente_emoji || (t.agente && t.agente.emoji) || "🤖";
    const color = t.agente_color || (t.agente && t.agente.color) || "#8a90a8";
    return `<span class="chip-agente" style="--color-agente:${esc(color)}"><span class="emoji">${esc(emoji)}</span>${esc(nombre)}</span>`;
  }

  function cabecera(titulo, subtitulo, accionesHtml) {
    // Sin titulo NI acciones, la barra entera se oculta: son ~70px de alto que
    // en el monitor de servidor no dicen nada y empujan todo fuera de pantalla.
    $("#cabecera").hidden = !titulo && !accionesHtml;
    $("#titulo-vista").textContent = titulo || "";
    $("#subtitulo-vista").textContent = subtitulo || "";
    $("#acciones-vista").innerHTML = accionesHtml || "";
  }

  function pararTimer() {
    if (estado.timer) { clearInterval(estado.timer); estado.timer = null; }
  }

  // Pinta SOLO si cambio algo. Un repintado que deja el mismo HTML igual se
  // nota: reinicia las animaciones de entrada y la pantalla "parpadea". Con el
  // avance del deploy llegando paso a paso, eso pasaba varias veces por minuto
  // (lo vio Ezequiel el 05/11: "se actualiza todo el tiempo y parpadea").
  function pintar(donde, html, silencioso) {
    const nodo = $(donde);
    if (!nodo) return false;
    if (silencioso && nodo.dataset.huella === html) return false;
    nodo.dataset.huella = html;
    nodo.innerHTML = html;
    return true;
  }

  function programarRefresco(fn, ms) {
    pararTimer();
    estado.timer = setInterval(() => {
      if (document.visibilityState === "visible" && $("#modal-fondo").hidden) fn(true);
    }, ms);
  }

  // ------------------------------------------------------------ login/app

  function mostrarLogin() {
    pararTimer();
    if (estado.reintentoVivo) { clearTimeout(estado.reintentoVivo); estado.reintentoVivo = null; }
    estado.vivoCaido = false;
    estado.temasPendientes = new Set();
    estado.raicesPendientes = new Set();
    if (estado.fuente) { estado.fuente.close(); estado.fuente = null; }
    $("#app").hidden = true;
    $("#login").hidden = false;
    formLogin("form-login");
    setTimeout(() => $("#login-email").focus(), 50);
  }

  async function mostrarApp() {
    $("#login").hidden = true;
    $("#app").hidden = false;
    $("#usuario-nombre").textContent = (estado.usuario.nombre || estado.usuario.email).split(" ")[0];
    try { estado.meta = await api("/api/meta"); } catch (e) { /* opcional */ }
    conectarVivo();
    renderizar();
    refrescarGloboChat();
  }

  // ------------------------------------------------------- en vivo (SSE)
  // El servidor avisa cada cambio y acá se refresca la vista activa al toque.
  // El sondeo periódico queda como respaldo por si el stream se corta.

  // Temas que viajan con root: hoy solo "tickets". Sirve para no vetar por hilo
  // una ráfaga que además trae temas sin raíz (que tienen que pasar siempre).
  const TEMAS_CON_RAIZ = new Set(["tickets"]);

  function conectarVivo() {
    if (estado.reintentoVivo) { clearTimeout(estado.reintentoVivo); estado.reintentoVivo = null; }
    if (estado.fuente) estado.fuente.close();
    const fuente = new EventSource("/api/vivo");
    estado.fuente = fuente;
    let temporizador;

    fuente.onopen = () => {
      estado.esperaVivo = 3000;
      if (!estado.vivoCaido) return;
      // Volvimos de una caída: no sabemos qué pasó mientras tanto, así que se
      // marca todo como sucio y se deja que la vista activa se repinte.
      estado.vivoCaido = false;
      ["tickets", "aprobaciones", "agentes", "mensajes", "telemetria", "contextos"]
        .forEach((t) => estado.temasPendientes.add(t));
      consumirPendientes();
    };

    // Se acumulan los TEMAS de toda la ráfaga, no el último evento. Antes el
    // debounce se quedaba solo con el último: un avisar_cambio("aprobaciones")
    // seguido de uno de "tickets" dentro de los 300 ms perdía el primero, y
    // parado en Aprobaciones no se enteraba de nada (ERR-0121).
    fuente.onmessage = (ev) => {
      let dato = {};
      try { dato = JSON.parse(ev.data); } catch (e) { return; }
      if (dato.que) estado.temasPendientes.add(dato.que);
      if (dato.root) estado.raicesPendientes.add(dato.root);
      clearTimeout(temporizador);  // agrupa ráfagas (crear + evento + cerrar)
      temporizador = setTimeout(consumirPendientes, 300);
    };

    // EventSource reintenta solo mientras el fallo sea de red, pero si el
    // reintento recibe un 502 del túnel o un 401 por sesión vencida, el navegador
    // cierra definitivamente y el canal queda muerto sin avisar. De ahí el backoff.
    fuente.onerror = () => {
      if (fuente.readyState !== EventSource.CLOSED) return;
      estado.vivoCaido = true;
      if (estado.reintentoVivo) return;
      estado.reintentoVivo = setTimeout(() => {
        estado.reintentoVivo = null;
        estado.esperaVivo = Math.min(estado.esperaVivo * 2, 30000);
        if (estado.usuario) conectarVivo();
      }, estado.esperaVivo);
    };
  }

  // Único consumidor de la ráfaga. Si no se puede repintar (pestaña oculta o
  // modal abierto) NO se descarta nada: queda acumulado hasta que se pueda.
  function consumirPendientes() {
    if (document.visibilityState !== "visible") return;
    if (!$("#modal-fondo").hidden) return;  // no pisar un modal abierto
    if (!estado.temasPendientes.size) return;
    const temas = estado.temasPendientes;
    const raices = estado.raicesPendientes;
    estado.temasPendientes = new Set();
    estado.raicesPendientes = new Set();
    refrescoVivo(temas, raices);
  }

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") consumirPendientes();
  });

  // Ordenado por VISTA y no por tema: así ninguna vista puede quedarse sin rama
  // y caer en el vacío. Antes la cadena final no contemplaba "aprobaciones", que
  // era justo la que se colgaba.
  function refrescoVivo(temas, raices) {
    const { vista, parametro } = rutaActual();
    refrescarCampana();  // campana y globo de aprobaciones: en toda ráfaga
    const toca = (...t) => t.some((x) => temas.has(x));

    if (vista === "tablero") {
      vistaTablero(true);  // el tablero resume todo: cualquier tema lo mueve
    } else if (vista === "tickets") {
      if (toca("tickets", "aprobaciones")) cargarTickets(true);
    } else if (vista === "ticket" && parametro) {
      if (!toca("tickets", "aprobaciones", "mensajes")) return;
      // El veto por hilo solo vale si TODOS los temas de la ráfaga viajan con
      // raíz. Si vino "aprobaciones" (que va sin root), la raíz de un ticket
      // ajeno que cayó en la misma ventana no lo puede vetar.
      const todosConRaiz = [...temas].every((t) => TEMAS_CON_RAIZ.has(t));
      if (todosConRaiz && raices.size && estado.ticketActual
          && !raices.has(estado.ticketActual.root)) return;
      const comentario = $("#comentario");
      if (comentario && comentario.value.trim()) return;  // no pisar lo que estás escribiendo
      vistaTicket(parametro);
    } else if (vista === "aprobaciones") {
      if (toca("aprobaciones", "tickets")) vistaAprobaciones(true);
    } else if (vista === "servidor") {
      if (toca("servidor")) vistaServidor(true);
    } else if (vista === "revisiones") {
      if (toca("revisiones")) vistaRevisiones(true);
    } else if (vista === "revision") {
      if (toca("revisiones") && !hayEdicionEnCurso()) vistaRevision(parametro, true);
    } else if (vista === "respaldos") {
      if (toca("servidor", "copias")) vistaRespaldos(true);
    } else if (vista === "ajustes") {
      if (toca("telemetria") && !hayEdicionEnCurso()) vistaAjustes();
    } else if (vista === "contextos") {
      const editor = $("#editor-contexto");
      if (toca("contextos") && (!editor || editor.dataset.sucio !== "1")) vistaContextos();
    } else if (vista === "agentes") {
      if (toca("agentes", "mensajes", "tickets")) vistaAgentes();
    } else if (vista === "chat") {
      if (toca("chat")) vistaChat(parametro, true);
    }
    if (toca("chat") && vista !== "chat") refrescarGloboChat();
  }

  $("#form-login").addEventListener("submit", (ev) => {
    ev.preventDefault();
    unaVez(botonSubmit(ev.target), async () => {
      const caja = $("#login .caja");
      $("#login-mensaje").textContent = "";
      try {
        estado.usuario = await api("/api/auth/login", {
          method: "POST",
          json: { email: $("#login-email").value, clave: $("#login-clave").value },
        });
        mostrarApp();
      } catch (e) {
        caja.classList.remove("error");
        void caja.offsetWidth; // reinicia la animación de sacudida
        caja.classList.add("error");
        $("#login-mensaje").textContent = e.message;
      }
    });
  });

  // ----- «¿Te olvidaste la contraseña?»: el link llega por mail, sin depender
  // de nadie (09/12). La caja del login muestra uno de sus tres formularios.
  let tokenReseteo = null;

  function formLogin(cual) {
    ["form-login", "form-olvide", "form-reset"].forEach((id) => { $("#" + id).hidden = id !== cual; });
    ["login-mensaje", "olvide-mensaje", "reset-mensaje"].forEach((id) => {
      $("#" + id).textContent = ""; $("#" + id).classList.remove("ok");
    });
  }

  function sacudir() {
    const caja = $("#login .caja");
    caja.classList.remove("error");
    void caja.offsetWidth;
    caja.classList.add("error");
  }

  function mostrarReset(token) {
    tokenReseteo = token;
    // fuera de la barra: que no quede en el historial ni en una captura
    history.replaceState(null, "", location.pathname);
    mostrarLogin();
    formLogin("form-reset");
    setTimeout(() => $("#reset-nueva").focus(), 50);
  }

  $("#login-olvido").addEventListener("click", () => {
    formLogin("form-olvide");
    $("#olvide-email").value = $("#login-email").value;
    setTimeout(() => $("#olvide-email").focus(), 50);
  });
  $("#olvide-volver").addEventListener("click", () => formLogin("form-login"));
  $("#reset-volver").addEventListener("click", () => formLogin("form-login"));

  $("#form-olvide").addEventListener("submit", (ev) => {
    ev.preventDefault();
    unaVez(botonSubmit(ev.target), async () => {
      const msj = $("#olvide-mensaje");
      msj.textContent = ""; msj.classList.remove("ok");
      try {
        const r = await api("/api/auth/olvide", { method: "POST",
          json: { email: $("#olvide-email").value } });
        msj.textContent = r.mensaje; msj.classList.add("ok");
      } catch (e) { sacudir(); msj.textContent = e.message; }
    });
  });

  $("#form-reset").addEventListener("submit", (ev) => {
    ev.preventDefault();
    unaVez(botonSubmit(ev.target), async () => {
      const msj = $("#reset-mensaje");
      const nueva = $("#reset-nueva").value;
      msj.textContent = "";
      try {
        if (nueva !== $("#reset-repetir").value) throw new Error("Las dos no coinciden");
        const r = await api("/api/auth/reset", { method: "POST",
          json: { token: tokenReseteo, nueva } });
        tokenReseteo = null;
        ev.target.reset();
        formLogin("form-login");
        $("#login-email").value = r.email || "";
        $("#login-mensaje").textContent = "Listo: entrá con la contraseña nueva.";
        $("#login-mensaje").classList.add("ok");
        setTimeout(() => $("#login-clave").focus(), 50);
      } catch (e) { sacudir(); msj.textContent = e.message; }
    });
  });

  $("#salir").addEventListener("click", async () => {
    try { await api("/api/auth/salir", { method: "POST" }); } catch (e) { /* da igual */ }
    estado.usuario = null;
    mostrarLogin();
  });

  // -------------------------------------------------------------- router

  function rutaActual() {
    const hash = location.hash.replace(/^#\/?/, "");
    const [vista, parametro] = hash.split("/");
    return { vista: vista || "tablero", parametro };
  }

  function navegar(ruta) {
    location.hash = "#/" + ruta;
  }

  window.addEventListener("hashchange", renderizar);

  $("#nav").addEventListener("click", (ev) => {
    const boton = ev.target.closest("button");
    if (boton) navegar(boton.dataset.vista);
  });

  function renderizar() {
    if (!estado.usuario) return;
    estado.gen++;  // invalida cualquier respuesta en vuelo de la vista anterior
    const { vista, parametro } = rutaActual();
    $$("#nav button").forEach((b) => b.classList.toggle(
      "activo", b.dataset.vista === (vista === "ticket" ? "tickets" : vista)
    ));
    $("#panel-notif").hidden = true;
    pararTimer();
    ocultarTooltipSeguro();
    if (vista === "tablero") vistaTablero();
    else if (vista === "tickets") vistaTickets();
    else if (vista === "ticket" && parametro) vistaTicket(parametro);
    else if (vista === "aprobaciones") vistaAprobaciones();
    else if (vista === "contextos") vistaContextos();
    else if (vista === "agentes") vistaAgentes();
    else if (vista === "servidor") vistaServidor();
    else if (vista === "revisiones") vistaRevisiones();
    else if (vista === "revision" && parametro) vistaRevision(parametro);
    else if (vista === "respaldos") vistaRespaldos();
    else if (vista === "ajustes") vistaAjustes();
    else if (vista === "chat") vistaChat(parametro);
    else vistaTablero();
    refrescarCampana();
    $("#app").classList.toggle("en-chat", vista === "chat");
  }

  // ------------------------------------------------- notificaciones (campana)

  async function refrescarCampana() {
    let datos;
    try { datos = await api("/api/notificaciones"); } catch (e) { return; }
    estado.notificaciones = datos;
    const globo = $("#globo-notif");
    globo.hidden = !datos.sin_leer;
    globo.textContent = datos.sin_leer > 99 ? "99+" : datos.sin_leer;
    const globoAp = $("#globo-aprobaciones");
    globoAp.hidden = !datos.aprobaciones_pendientes;
    globoAp.textContent = datos.aprobaciones_pendientes;
    if (!$("#panel-notif").hidden) pintarPanelNotif();
  }

  function pintarPanelNotif() {
    const panel = $("#panel-notif");
    const lista = (estado.notificaciones && estado.notificaciones.notificaciones) || [];
    panel.innerHTML = `
      <header>
        <h3>🔔 Notificaciones</h3>
        ${lista.some((n) => !n.leida) ? '<button id="marcar-todas">Marcar todas leídas</button>' : ""}
      </header>
      ${lista.length ? lista.map((n) => `
        <div class="notif ${n.leida ? "" : "sin-leer"} ${esc(n.tipo)} ${n.prioridad === "alta" ? "alta" : ""}"
             data-id="${n.id}" data-enlace="${esc(n.enlace)}">
          <div class="t">${esc(n.titulo)}</div>
          <div class="d">${esc(n.detalle)}${n.detalle ? " · " : ""}${hace(n.creado)}</div>
        </div>`).join("") : '<div class="vacio" style="padding:22px">Sin notificaciones</div>'}`;
    const marcar = $("#marcar-todas", panel);
    if (marcar) marcar.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      try { await api("/api/notificaciones/leidas", { method: "POST", json: {} }); refrescarCampana(); }
      catch (e) { aviso(e.message, "error"); }
    });
    panel.querySelectorAll(".notif").forEach((nodo) => {
      nodo.addEventListener("click", async () => {
        try { await api("/api/notificaciones/leidas", { method: "POST", json: { id: nodo.dataset.id } }); }
        catch (e) { /* seguir igual */ }
        panel.hidden = true;
        if (nodo.dataset.enlace) location.hash = nodo.dataset.enlace;
        else refrescarCampana();
      });
    });
  }

  $("#campana").addEventListener("click", (ev) => {
    ev.stopPropagation();
    const panel = $("#panel-notif");
    panel.hidden = !panel.hidden;
    if (!panel.hidden) pintarPanelNotif();
  });
  document.addEventListener("click", (ev) => {
    const panel = $("#panel-notif");
    if (!panel.hidden && !panel.contains(ev.target)) panel.hidden = true;
  });

  function ocultarTooltipSeguro() {
    const t = $("#tooltip-grafico");
    if (t) t.hidden = true;
  }

  // UN solo listener delegado sobre el nodo persistente #vista: las vistas solo
  // reemplazan innerHTML, así que registrar listeners por-vista sobre #vista los
  // acumulaba para siempre (hallazgo de la revisión adversaria).
  $("#vista").addEventListener("click", (ev) => {
    const ref = ev.target.closest(".codigo-ref");
    if (ref && ref.dataset.codigo) {
      navegar("ticket/" + ref.dataset.codigo);
      return;
    }
    const editar = ev.target.closest(".editar");
    if (editar) {
      const a = estado.agentesCache.find((x) => x.id === parseInt(editar.dataset.id));
      if (a) modalAgente(a);
      return;
    }
    const mensajear = ev.target.closest(".mensajear");
    if (mensajear) {
      const a = estado.agentesCache.find((x) => x.id === parseInt(mensajear.dataset.id));
      if (a) modalMensaje(a);
    }
  });

  // Selector de servidor. Delegado y registrado UNA vez sobre #vista, que es
  // persistente: registrarlo dentro de la vista acumularía uno por repintado.
  $("#vista").addEventListener("click", (ev) => {
    const b = ev.target.closest(".selector-hosts .opcion");
    if (!b || b.classList.contains("activa")) return;
    estado.hostSel = b.dataset.host;
    try { localStorage.setItem("sebidev.host", estado.hostSel); } catch (e) { /* modo privado */ }
    estado.ultimoServidor = null;  // forzar repintado completo del host nuevo
    vistaServidor(true);
  });

  // Chips de ventana temporal del monitor de servidor. Delegado y una sola vez,
  // por el mismo motivo que manejarDecision: #vista es persistente.
  $("#vista").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-chips-horas] button");
    if (!b) return;
    estado.horasServidor = parseInt(b.dataset.horas, 10) || 6;
    $$("[data-chips-horas] button").forEach((x) => x.classList.toggle(
      "activo", x.dataset.horas === b.dataset.horas));
    $$(".graficos-host").forEach(pintarSerie);
  });

  // Mismo motivo, misma cura: estaba registrado adentro de vistaAprobaciones, o
  // sea uno por repintado. Con el refresco en vivo andando, un clic en "Aprobar"
  // habría mandado un POST por cada repintado acumulado.
  $("#vista").addEventListener("click", manejarDecision);
  $("#vista").addEventListener("click", manejarMantenimiento);
  // Desplegar/plegar un bloque de comandos largo. Delegado y registrado UNA vez:
  // #vista es persistente y engancharlo por render acumulaba listeners.
  $("#vista").addEventListener("click", (ev) => {
    const b = ev.target.closest(".bloque-cmd .ver-todo");
    if (!b) return;
    const caja = b.closest(".bloque-cmd");
    const plegado = caja.classList.toggle("plegado");
    b.textContent = plegado ? `Ver las ${b.dataset.n} líneas` : "Plegar";
  });

  // ------------------------------------------------------------- tablero

  async function vistaTablero(silencioso) {
    if (!silencioso) {
      cabecera("Tablero", "El pulso del trabajo de tus agentes",
        `<div class="chips" id="chips-dias">
          ${[7, 30, 90].map((d) => `<button data-dias="${d}" class="${estado.dias === d ? "activo" : ""}">${d} días</button>`).join("")}
        </div>`);
      $("#chips-dias").addEventListener("click", (ev) => {
        const b = ev.target.closest("button");
        if (!b) return;
        estado.dias = parseInt(b.dataset.dias);
        vistaTablero();
      });
      $("#vista").innerHTML = '<div class="spinner"></div>';
    }

    const gen = estado.gen;
    let s;
    try { s = await api("/api/stats?dias=" + estado.dias); }
    catch (e) { if (!silencioso && gen === estado.gen) $("#vista").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;  // el usuario ya navegó a otra vista

    // Refresco silencioso sin cambios: no se re-renderiza (evita re-animar todo).
    const foto = JSON.stringify(s);
    if (silencioso && foto === estado.ultimoTablero) return;
    estado.ultimoTablero = foto;
    ocultarTooltipSeguro();

    if (!s.kpis.tickets_total) {
      $("#vista").innerHTML = `
        <div class="vacio anim">
          <span class="emoji">🎫</span>
          <h2 style="margin-bottom:8px">Todavía no hay tickets</h2>
          <p>Cuando le pidas trabajo a una sesión, va a aparecer acá.<br>
          El contrato de la API para tus agentes está en <a href="#/ajustes">Ajustes</a>.</p>
        </div>`;
      programarRefresco(vistaTablero, 60000);
      return;
    }

    const k = s.kpis;
    const fmtUsd = (n) => "US$ " + (n || 0).toLocaleString("es-AR", { maximumFractionDigits: 2 });
    const kpis = [
      { clave: "abiertos", valor: k.abiertos, etiqueta: "Pendientes ahora", glow: "rgba(240,163,94,.14)", detalle: `<b>${k.en_progreso}</b> en progreso${k.en_espera ? ` · <b>${k.en_espera}</b> ⏸️ esperándote` : ""}` },
      { clave: "creados", valor: k.creados_periodo, etiqueta: `Creados (${s.dias} d)`, glow: "rgba(144,133,233,.14)", detalle: `<b>${k.cerrados_periodo}</b> cerrados` },
      { clave: "errores", valor: k.errores_periodo, etiqueta: `Errores (${s.dias} d)`, glow: "rgba(230,103,103,.14)", detalle: `tasa <b>${Math.round(k.tasa_error * 100)}%</b>` },
      { clave: "tokens", valor: k.tokens_periodo, etiqueta: `Tokens declarados (${s.dias} d)`, formato: F.tokens, glow: "rgba(57,135,229,.14)", detalle: s.medido ? `medidos <b>${F.tokens(s.medido.tokens_periodo)}</b> ⚡` : `total histórico <b>${F.tokens(k.tokens_total)}</b>` },
      // Mediana como titular: un solo ticket con un loop de eventos torcería el
      // promedio; el promedio y el transcurrido quedan como detalle, con nombre.
      { clave: "resolucion", valor: k.trabajo_mediana_seg, etiqueta: "Trabajo por ticket (mediana)", formato: F.dur, glow: "rgba(78,199,127,.14)", detalle: `promedio <b>${F.dur(k.duracion_prom_seg)}</b> · transcurrido <b>${F.dur(k.transcurrido_prom_seg)}</b> · ${k.trabajo_prom_n || 0} medidos` },
    ];
    if (s.medido) {
      kpis.push({
        clave: "costo", valor: s.medido.costo_periodo, etiqueta: `Costo medido (${s.dias} d)`,
        formato: fmtUsd, glow: "rgba(201,133,0,.14)",
        detalle: `<b>${s.medido.sesiones_periodo}</b> sesiones · OTel`,
      });
    }

    $("#vista").innerHTML = `
      <div class="grilla-kpis">
        ${kpis.map((x, i) => `
          <div class="tarjeta kpi anim" data-drill="${x.clave}" title="Ver los tickets detrás de este número" style="--i:${i}; --kpi-glow:${x.glow}">
            <div class="valor" data-kpi="${x.clave}">0</div>
            <div class="etiqueta">${x.etiqueta}</div>
            <div class="detalle">${x.detalle || ""}</div>
          </div>`).join("")}
      </div>
      <div class="grilla-tablero">
        <div class="tarjeta col-7 anim" style="--i:5"><h3>Tickets por día</h3><div class="grafico" id="g-dias"></div></div>
        <div class="tarjeta col-5 anim" style="--i:6"><h3>Tickets por agente (${s.dias} d)</h3><div id="g-agentes"></div></div>
        ${s.medido ? `
        <div class="tarjeta col-7 anim" style="--i:7"><h3>Tokens medidos por día · OTel ⚡</h3><div class="grafico" id="g-medido"></div></div>
        <div class="tarjeta col-5 anim" style="--i:8"><h3>Por modelo (medido)</h3><div id="g-modelos"></div></div>` : ""}
        <div class="tarjeta col-7 anim" style="--i:9"><h3>Tokens declarados por día</h3><div class="grafico" id="g-tokens"></div></div>
        <div class="tarjeta col-5 anim" style="--i:10"><h3>Por estado</h3><div class="grafico" id="g-estados"></div></div>
        <div class="tarjeta col-12 anim" style="--i:11"><h3>Actividad reciente</h3><div class="linea-tiempo" id="actividad"></div></div>
      </div>`;

    kpis.forEach((x) => G.contarHasta($(`[data-kpi="${x.clave}"]`), x.valor || 0, x.formato));

    // Drill-down: cada tarjeta lleva a la lista con los filtros ya puestos.
    // día ARGENTINO, el mismo que calcula /api/stats en el server
    const desdePeriodo = new Date(Date.now() - (s.dias - 1) * 86400000)
      .toLocaleDateString("sv-SE", { timeZone: TZ_AR });
    const DRILLS = {
      abiertos: { estado: "sin_cerrar" },
      creados: { desde: desdePeriodo },
      errores: { tipo: "error", desde: desdePeriodo },
      tokens: { desde: desdePeriodo, orden: "tokens" },
      resolucion: { estado: "cerrado", desde: desdePeriodo },
    };
    $(".grilla-kpis").addEventListener("click", (ev) => {
      const kpi = ev.target.closest("[data-drill]");
      if (kpi && DRILLS[kpi.dataset.drill]) irATicketsCon(DRILLS[kpi.dataset.drill]);
    });

    G.barrasApiladas($("#g-dias"), s.por_dia, [
      { clave: "desarrollo", nombre: "Desarrollo", color: "#9085e9" },
      { clave: "research", nombre: "Research", color: "#3987e5" },
      { clave: "error", nombre: "Error", color: "#e66767" },
    ]);
    G.dona($("#g-estados"), [
      { nombre: "Abierto", clave: "abierto", valor: s.por_estado.abierto, color: "#d95926" },
      { nombre: "En progreso", clave: "en_progreso", valor: s.por_estado.en_progreso, color: "#3987e5" },
      // en_espera faltaba: sus tickets no se dibujaban y el numero del centro
      // (que suma los items) quedaba por debajo del total real.
      { nombre: "En espera", clave: "en_espera", valor: s.por_estado.en_espera, color: "#9085e9" },
      { nombre: "Cerrado", clave: "cerrado", valor: s.por_estado.cerrado, color: "#199e70" },
    ], { alClick: (item) => irATicketsCon({ estado: item.clave }) });
    G.area($("#g-tokens"), s.por_dia, { clave: "tokens", color: "#d95926" });
    if (s.medido) {
      G.area($("#g-medido"), s.por_dia.map((d) => ({ fecha: d.fecha, medido: s.medido.por_dia[d.fecha] || 0 })),
        { clave: "medido", color: "#3987e5" });
      G.barrasH($("#g-modelos"), s.medido.por_modelo.map((m) => ({
        etiqueta: m.modelo.replace(/^claude-/, ""), valor: m.tokens,
      })), { formato: F.tokens });
    }
    G.barrasH($("#g-agentes"), s.por_agente.map((a) => ({
      etiqueta: a.nombre, emoji: a.emoji, valor: a.tickets, slug: a.slug,
    })), { alClick: (item) => irATicketsCon({ agente: item.slug, desde: desdePeriodo }) });

    $("#actividad").innerHTML = s.actividad.length ? s.actividad.map((e, i) => `
      <div class="evento ${esc(e.tipo)}" style="--i:${i}">
        <span class="punto"></span>
        <div class="cuando">${fecha(e.ts)} · ${hace(e.ts)}</div>
        <div class="que">${NOMBRE_EVENTO[e.tipo] || "•"} <span class="codigo-ref" data-codigo="${esc(e.codigo)}">${esc(e.codigo)}</span>
          ${esc(e.detalle || e.titulo)}</div>
      </div>`).join("") : '<div class="vacio" style="padding:14px">Sin actividad</div>';

    programarRefresco(vistaTablero, 60000);
  }

  // ------------------------------------------------------------- tickets

  function filtrosLimpios() {
    return { q: "", tipo: "", agente: "", proyecto: "", estado: "", solo_raiz: false, desde: "", orden: "" };
  }

  function filtrosQuery() {
    const f = estado.filtros;
    const p = new URLSearchParams();
    if (f.q) p.set("q", f.q);
    if (f.tipo) p.set("tipo", f.tipo);
    if (f.agente) p.set("agente", f.agente);
    if (f.proyecto) p.set("proyecto", f.proyecto);
    if (f.solo_raiz) p.set("solo_raiz", "1");
    if (f.desde) p.set("desde", f.desde);
    if (f.orden) p.set("orden", f.orden);
    if (estado.modoTickets === "lista" && f.estado) p.set("estado", f.estado);
    return p.toString() ? "?" + p.toString() : "";
  }

  // Drill-down desde el tablero: arma los filtros y salta a la lista de tickets.
  function irATicketsCon(extra) {
    estado.filtros = Object.assign(filtrosLimpios(), extra);
    estado.modoTickets = "lista";
    estado.ultimoTickets = null;
    if (rutaActual().vista === "tickets") vistaTickets();
    else navegar("tickets");
  }

  async function vistaTickets(silencioso) {
    if (!silencioso) {
      cabecera("Tickets", "Todo lo que pediste y cómo terminó",
        `<div class="chips" id="chips-modo">
           <button data-modo="kanban" class="${estado.modoTickets === "kanban" ? "activo" : ""}">Kanban</button>
           <button data-modo="lista" class="${estado.modoTickets === "lista" ? "activo" : ""}">Lista</button>
         </div>
         <button class="boton primario" id="nuevo-ticket">＋ Nuevo ticket</button>`);
      $("#chips-modo").addEventListener("click", (ev) => {
        const b = ev.target.closest("button");
        if (!b) return;
        estado.modoTickets = b.dataset.modo;
        vistaTickets();
      });
      $("#nuevo-ticket").addEventListener("click", modalNuevoTicket);

      const f = estado.filtros;
      $("#vista").innerHTML = `
        <div class="filtros anim">
          <input class="campo" id="f-q" placeholder="Buscar por título, código…" value="${esc(f.q)}">
          <select class="campo" id="f-tipo">
            <option value="">Tipo: todos</option>
            <option value="desarrollo" ${f.tipo === "desarrollo" ? "selected" : ""}>Desarrollo</option>
            <option value="research" ${f.tipo === "research" ? "selected" : ""}>Research</option>
            <option value="error" ${f.tipo === "error" ? "selected" : ""}>Error</option>
          </select>
          <select class="campo" id="f-agente">
            <option value="">Agente: todos</option>
            ${estado.meta.agentes.map((a) => `<option value="${esc(a.slug)}" ${f.agente === a.slug ? "selected" : ""}>${esc(a.emoji)} ${esc(a.nombre)}</option>`).join("")}
          </select>
          <select class="campo" id="f-proyecto">
            <option value="">Proyecto: todos</option>
            ${estado.meta.proyectos.map((p) => `<option ${f.proyecto === p ? "selected" : ""}>${esc(p)}</option>`).join("")}
          </select>
          ${estado.modoTickets === "lista" ? `
          <select class="campo" id="f-estado">
            <option value="">Estado: todos</option>
            <option value="sin_cerrar" ${f.estado === "sin_cerrar" || f.estado === "pendiente" ? "selected" : ""}>Sin cerrar (todos)</option>
            ${Object.entries(NOMBRE_ESTADO).map(([v, n]) => `<option value="${v}" ${f.estado === v ? "selected" : ""}>${n}</option>`).join("")}
          </select>` : ""}
          <label style="display:inline-flex; gap:7px; align-items:center; font-size:13px; color:var(--tinta-2); cursor:pointer">
            <input type="checkbox" id="f-raiz" ${f.solo_raiz ? "checked" : ""}> Solo principales
          </label>
          ${f.desde ? `<button class="boton chico" data-limpiar="desde" title="Quitar el filtro de fecha">📅 desde ${f.desde.slice(8, 10)}/${f.desde.slice(5, 7)} ✕</button>` : ""}
          ${f.orden === "tokens" ? `<button class="boton chico" data-limpiar="orden" title="Quitar el orden por tokens">⚡ por tokens ✕</button>` : ""}
        </div>
        <div id="zona-tickets"><div class="spinner"></div></div>`;

      let debounce;
      $("#f-q").addEventListener("input", (ev) => {
        clearTimeout(debounce);
        debounce = setTimeout(() => { estado.filtros.q = ev.target.value.trim(); cargarTickets(); }, 300);
      });
      [["f-tipo", "tipo"], ["f-agente", "agente"], ["f-proyecto", "proyecto"], ["f-estado", "estado"]].forEach(([id, clave]) => {
        const nodo = $("#" + id);
        if (nodo) nodo.addEventListener("change", (ev) => { estado.filtros[clave] = ev.target.value; cargarTickets(); });
      });
      $("#f-raiz").addEventListener("change", (ev) => { estado.filtros.solo_raiz = ev.target.checked; cargarTickets(); });
      $(".filtros").addEventListener("click", (ev) => {
        const limpiar = ev.target.closest("[data-limpiar]");
        if (limpiar) {
          estado.filtros[limpiar.dataset.limpiar] = "";
          vistaTickets();
        }
      });
      configurarZonaTickets($("#zona-tickets"));
    }

    cargarTickets(silencioso);
    programarRefresco(vistaTickets, 45000);
  }

  // Los listeners van UNA vez sobre el nodo #zona-tickets recién creado; los
  // repintados solo tocan innerHTML. Antes se agregaban en cada repintado
  // (cada 45 s) y un drop terminaba disparando N PATCH (revisión adversaria).
  function configurarZonaTickets(zona) {
    zona.addEventListener("click", clickEnFicha);

    let arrastrado = null;
    zona.addEventListener("dragstart", (ev) => {
      const ficha = ev.target.closest(".ficha");
      if (!ficha) return;
      arrastrado = ficha;
      ficha.classList.add("arrastrando");
      ev.dataTransfer.effectAllowed = "move";
    });
    zona.addEventListener("dragend", () => {
      if (arrastrado) arrastrado.classList.remove("arrastrando");
      $$(".columna", zona).forEach((c) => c.classList.remove("sobre"));
      arrastrado = null;
    });
    zona.addEventListener("dragover", (ev) => {
      const col = ev.target.closest(".columna");
      if (!col || !arrastrado) return;
      ev.preventDefault();
      $$(".columna", zona).forEach((c) => c.classList.toggle("sobre", c === col));
    });
    zona.addEventListener("drop", async (ev) => {
      const col = ev.target.closest(".columna");
      if (!col || !arrastrado) return;
      ev.preventDefault();
      const nuevoEstado = col.dataset.estado;
      const codigo = arrastrado.dataset.codigo;
      arrastrado = null;
      try {
        await api("/api/tickets/" + codigo, { method: "PATCH", json: { estado: nuevoEstado } });
        aviso(`${codigo} → ${NOMBRE_ESTADO[nuevoEstado]}`, "ok");
        cargarTickets(true);
      } catch (e) { aviso(e.message, "error"); }
    });
  }

  async function cargarTickets(silencioso) {
    const zona = $("#zona-tickets");
    if (!zona) return;
    const gen = estado.gen;
    const seq = ++estado.cargaSeq;
    let tickets;
    try { tickets = await api("/api/tickets" + filtrosQuery()); }
    catch (e) { if (!silencioso && gen === estado.gen) zona.innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen || seq !== estado.cargaSeq) return;  // llegó tarde

    const foto = JSON.stringify(tickets) + estado.modoTickets;
    if (silencioso && foto === estado.ultimoTickets) return;
    estado.ultimoTickets = foto;
    ocultarTooltipSeguro();

    if (!tickets.length) {
      zona.innerHTML = `<div class="vacio anim"><span class="emoji">🌵</span>No hay tickets con estos filtros</div>`;
      return;
    }
    if (estado.modoTickets === "kanban") pintarKanban(zona, tickets);
    else pintarLista(zona, tickets);
  }

  function fichaTicket(t, i) {
    const extras = [];
    if (t.proyecto) extras.push(`<span>📁 ${esc(t.proyecto)}</span>`);
    if (t.tokens) extras.push(`<span>⚡ ${F.tokens(t.tokens)}</span>`);
    extras.push(`<span>${hace(t.creado)}</span>`);
    const hilo = (t.hilo_tickets || 0) > 1
      ? `<span class="hilo-mini" title="${t.hilo_tickets} tickets en el hilo, ${t.hilo_errores} errores">🧵 ${t.hilo_tickets}${t.hilo_errores ? ` · ⚠️ ${t.hilo_errores}` : ""}</span>`
      : "";
    return `
      <div class="ficha anim" style="--i:${Math.min(i, 12)}" draggable="true" data-id="${t.id}" data-codigo="${esc(t.codigo)}">
        <div class="fila1">${badgeCodigo(t)}<span style="margin-left:auto">${urgenciaHtml(t)}</span></div>
        <div class="titulo">${esc(t.titulo)}</div>
        <div class="fila2">${chipAgente(t)}${extras.join("")}${hilo}</div>
      </div>`;
  }

  function pintarKanban(zona, tickets) {
    const columnas = ["abierto", "en_progreso", "en_espera", "cerrado"];
    zona.innerHTML = `<div class="kanban">` + columnas.map((col) => {
      const del = tickets.filter((t) => t.estado === col);
      return `
        <div class="columna" data-estado="${col}">
          <header>${pastillaEstado(col)}<span class="cuenta">${del.length}</span></header>
          <div class="lista">${del.map(fichaTicket).join("") || '<div class="vacio" style="padding:18px 6px; font-size:13px">Nada por acá</div>'}</div>
        </div>`;
    }).join("") + `</div>`;
  }

  function clickEnFicha(ev) {
    const ficha = ev.target.closest(".ficha, tr[data-codigo]");
    if (ficha) navegar("ticket/" + ficha.dataset.codigo);
  }

  function pintarLista(zona, tickets) {
    zona.innerHTML = `
      <div class="tabla-envoltorio anim">
        <table class="tabla">
          <thead><tr>
            <th>Código</th><th>Título</th><th>Agente</th><th>Estado</th><th>Urgencia</th>
            <th class="num">Tokens</th><th class="num">Intentos</th><th>Creado</th><th class="num">Trabajo (est.)</th>
          </tr></thead>
          <tbody>
            ${tickets.map((t) => `
              <tr data-codigo="${esc(t.codigo)}">
                <td>${badgeCodigo(t)}</td>
                <td class="corta" title="${esc(t.titulo)}">${esc(t.titulo)}${(t.hilo_tickets || 0) > 1 ? ` <span style="color:var(--tinta-3)">🧵${t.hilo_tickets}</span>` : ""}</td>
                <td>${chipAgente(t) || "—"}</td>
                <td>${pastillaEstado(t.estado)}</td>
                <td>${urgenciaHtml(t)}</td>
                <td class="num">${t.tokens ? F.tokens(t.tokens) : "—"}</td>
                <td class="num">${t.intentos || 1}</td>
                <td>${fecha(t.creado)}</td>
                <td class="num">${t.trabajo_estimado_seg != null ? F.dur(t.trabajo_estimado_seg) : "—"}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>`;
  }

  function modalNuevoTicket() {
    const m = abrirModal(`
      <h2>Nuevo ticket</h2>
      <form id="form-nuevo">
        <div class="form-grilla">
          <div class="ancho"><label>Título</label><input class="campo" name="titulo" required maxlength="200"></div>
          <div><label>Tipo</label>
            <select class="campo" name="tipo"><option value="desarrollo">Desarrollo</option><option value="research">Research</option><option value="error">Error</option></select></div>
          <div><label>Agente</label>
            <select class="campo" name="agente"><option value="">—</option>
              ${estado.meta.agentes.map((a) => `<option value="${esc(a.slug)}">${esc(a.emoji)} ${esc(a.nombre)}</option>`).join("")}
            </select></div>
          <div><label>Proyecto</label><input class="campo" name="proyecto" list="lista-proyectos">
            <datalist id="lista-proyectos">${estado.meta.proyectos.map((p) => `<option>${esc(p)}</option>`).join("")}</datalist></div>
          <div><label>Categoría</label><input class="campo" name="categoria" list="lista-categorias">
            <datalist id="lista-categorias">${estado.meta.categorias.map((c) => `<option>${esc(c)}</option>`).join("")}</datalist></div>
          <div><label>Impacto</label>
            <select class="campo" name="impacto">
              <option value="bajo">Bajo</option><option value="medio" selected>Medio</option>
              <option value="alto">Alto</option><option value="critico">Crítico</option>
            </select></div>
          <div><label>Urgencia</label>
            <select class="campo" name="urgencia">
              <option value="">Automática ⚡</option>
              <option value="baja">Baja</option><option value="media">Media</option>
              <option value="alta">Alta</option><option value="critica">Crítica</option>
            </select></div>
          <div class="ancho"><label>Ticket padre (código, opcional)</label><input class="campo" name="parent_codigo" placeholder="DEV-0001"></div>
          <div class="ancho"><label>Descripción</label><textarea class="campo" name="descripcion" rows="4"></textarea></div>
          <div class="ancho" id="caja-traceback" hidden>
            <label>Traceback / mensaje exacto que viste ⚠️</label>
            <textarea class="campo mono" name="traceback" rows="8" spellcheck="false"
              style="font-size:12.5px; line-height:1.5"
              placeholder="Pegá acá el cartel de error completo de Odoo, el traceback del cliente o del servidor. Cuanto más literal, mejor diagnostica."></textarea>
            <div style="font-size:12px; color:var(--tinta-3); margin-top:5px">
              Al ser tipo Error se asigna solo a 🩺 Diagnóstico, que lo investiga y propone el arreglo en Aprobaciones.
            </div>
          </div>
        </div>
        <div class="acciones">
          <button type="button" class="boton" id="cancelar">Cancelar</button>
          <button type="submit" class="boton primario">Crear</button>
        </div>
      </form>`);
    $("#cancelar", m).addEventListener("click", cerrarModal);
    // Tipo Error ⇒ caja de traceback y ruteo automático a Diagnóstico (DEV-0255):
    // cubre los errores que el log del servidor no ve (UserError, JS del cliente).
    const selTipo = m.querySelector('select[name="tipo"]');
    const cajaTb = $("#caja-traceback", m);
    const alternarTraceback = () => { cajaTb.hidden = selTipo.value !== "error"; };
    selTipo.addEventListener("change", alternarTraceback);
    alternarTraceback();
    $("#form-nuevo", m).addEventListener("submit", (ev) => {
      ev.preventDefault();
      unaVez(botonSubmit(ev.target), async () => {
        const datos = Object.fromEntries(new FormData(ev.target).entries());
        if (datos.tipo === "error") {
          if (datos.traceback && datos.traceback.trim()) {
            datos.descripcion = (datos.descripcion ? datos.descripcion.trim() + "\n\n" : "")
              + "--- Traceback / mensaje reportado por Ezequiel ---\n" + datos.traceback.trim();
          }
          if (!datos.agente) datos.agente = "diagnostico";
          if (!datos.categoria) datos.categoria = "uso";
        }
        delete datos.traceback;
        Object.keys(datos).forEach((k) => { if (!datos[k]) delete datos[k]; });
        try {
          const t = await api("/api/tickets", { method: "POST", json: datos });
          cerrarModal();
          aviso(`Ticket ${t.codigo} creado`, "ok");
          navegar("ticket/" + t.codigo);
        } catch (e) { aviso(e.message, "error"); }
      });
    });
  }

  // ------------------------------------------------------------- detalle

  async function vistaTicket(codigo) {
    cabecera("Ticket", "", "");
    $("#vista").innerHTML = '<div class="spinner"></div>';
    const gen = estado.gen;
    let t;
    try { t = await api("/api/tickets/" + encodeURIComponent(codigo)); }
    catch (e) { if (gen === estado.gen) $("#vista").innerHTML = `<div class="vacio"><span class="emoji">🔍</span>${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;
    estado.ticketActual = { codigo: t.codigo, root: t.root_id };

    cabecera(t.codigo, t.tipo === "error" ? "Ticket de error" : "Ticket de desarrollo", "");
    const s = t.stats_hilo;
    const esRaiz = !t.parent_id;

    const acciones = [];
    if (t.estado === "abierto" || t.estado === "en_espera") {
      acciones.push(`<button class="boton" data-accion="iniciar">▶ ${t.estado === "en_espera" ? "Retomar" : "Iniciar"}</button>`);
    }
    if (t.estado === "en_progreso") {
      acciones.push(`<button class="boton" data-accion="esperar" title="Marca que espera una decisión (el trabajo se estima solo de la actividad)">⏸ Poner en espera</button>`);
    }
    if (t.estado !== "cerrado") {
      acciones.push(`<button class="boton" data-accion="cerrar">✔ Cerrar</button>`);
      acciones.push(`<button class="boton" data-accion="error">⚠ Derivar error</button>`);
    } else {
      acciones.push(`<button class="boton" data-accion="reabrir">♻ Reabrir</button>`);
    }
    acciones.push(`<button class="boton peligro" data-accion="borrar">🗑 Borrar</button>`);

    const meta = [
      ["Estado", pastillaEstado(t.estado) + (t.resultado ? ` <span style="color:var(--tinta-3); font-size:12px">(${esc(t.resultado)})</span>` : "")],
      ["Urgencia", urgenciaHtml(t)],
      ["Impacto", esc(t.impacto)],
      ["Proyecto", esc(t.proyecto) || "—"],
      ["Categoría", esc(t.categoria) || "—"],
      ["Modelo", esc(t.modelo) || "—"],
      ["Esfuerzo", esc(t.esfuerzo) || "—"],
      ["Tokens", t.tokens ? F.tokens(t.tokens) : "—"],
      ["Intentos", t.intentos || 1],
      ["Creado", fecha(t.creado)],
      ["Iniciado", fecha(t.iniciado)],
      ["Cerrado", fecha(t.cerrado)],
      ["Trabajo (est.)", t.trabajo_estimado_seg != null ? F.dur(t.trabajo_estimado_seg) : "—"],
      ["Transcurrido", t.duracion_seg != null ? F.dur(t.duracion_seg) : (t.estado !== "cerrado" ? hace(t.creado).replace("hace ", "") : "—")],
      ["Commit", t.commit_hash ? `<span class="mono" style="font-size:12.5px">${esc(t.commit_hash.slice(0, 10))}</span>` : "—"],
    ];

    $("#vista").innerHTML = `
      <button class="volver" id="volver">← Volver a tickets</button>
      <div class="detalle-cabecera anim">
        ${badgeCodigo(t).replace('class="badge', 'class="codigo-grande badge')}
        <h1>${esc(t.titulo)}</h1>
        <div class="derecha">${chipAgente(t)}</div>
      </div>
      <div class="grilla-meta anim" style="--i:1">
        ${meta.map(([k, v]) => `<div class="dato"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("")}
      </div>
      ${t.descripcion ? `<div class="tarjeta anim" style="--i:2; margin-bottom:16px"><h3>Descripción</h3><div class="descripcion">${esc(t.descripcion)}</div></div>` : ""}

      <div class="tarjeta anim" style="--i:3; margin-bottom:16px">
        <h3>🧵 Hilo ${esRaiz ? "" : `· nace de <span class="codigo-ref mono" data-codigo="${esc(raizDe(t))}" style="color:var(--marca); cursor:pointer">${esc(raizDe(t))}</span>`}</h3>
        <div class="banda-hilo">
          <div class="item"><div class="v">${s.tickets}</div><div class="k">tickets</div></div>
          <div class="item"><div class="v" style="color:${s.errores ? "var(--rojo)" : "inherit"}">${s.errores}</div><div class="k">errores</div></div>
          <div class="item"><div class="v" style="color:${s.abiertos ? "var(--abierto)" : "var(--cerrado)"}">${s.abiertos}</div><div class="k">abiertos</div></div>
          <div class="item"><div class="v">${F.tokens(s.tokens)}</div><div class="k">tokens del hilo</div></div>
          <div class="item"><div class="v">${F.dur(s.trabajo_estimado_seg)}</div><div class="k">trabajo (est.)</div></div>
          <div class="item"><div class="v">${F.dur(s.duracion_seg)}</div><div class="k">punta a punta</div></div>
          <div class="item"><div class="v">${s.intentos}</div><div class="k">intentos</div></div>
          <div class="item"><div class="v">${s.agentes.map((a) => esc(a.emoji)).join(" ") || "—"}</div><div class="k">agentes</div></div>
        </div>
        <div class="arbol" id="arbol"></div>
      </div>

      <div class="grilla-tablero">
        <div class="tarjeta col-7 anim" style="--i:4">
          <div style="display:flex; align-items:center; margin-bottom:12px">
            <h3 style="margin:0">Historial</h3>
            <div class="chips" style="margin-left:auto" id="chips-historial">
              <button data-alcance="ticket" class="activo">Este ticket</button>
              <button data-alcance="hilo">Todo el hilo</button>
            </div>
          </div>
          <div style="display:flex; gap:8px; margin-bottom:16px">
            <input class="campo" id="comentario" placeholder="Agregar un comentario…" style="flex:1">
            <button class="boton" id="comentar">💬</button>
          </div>
          <div class="linea-tiempo" id="historial"></div>
        </div>
        <div class="tarjeta col-5 anim" style="--i:5">
          <h3>Acciones</h3>
          <div style="display:flex; flex-direction:column; gap:9px" id="acciones-ticket">${acciones.join("")}</div>
        </div>
      </div>`;

    $("#volver").addEventListener("click", () => navegar("tickets"));

    // ---- árbol del hilo
    const porId = {};
    t.hilo.forEach((h) => { porId[h.id] = h; });
    function nivelDe(h) {
      let n = 0, actual = h;
      while (actual.parent_id && porId[actual.parent_id]) { n++; actual = porId[actual.parent_id]; }
      return n;
    }
    $("#arbol").innerHTML = t.hilo.map((h, i) => {
      const nivel = nivelDe(h);
      return `
        <div class="nodo ${h.id === t.id ? "actual" : ""} ${nivel ? "hijo" : ""} anim" style="--nivel:${nivel}; --i:${i}" data-codigo="${esc(h.codigo)}">
          ${badgeCodigo(h)}
          <span class="titulo">${esc(h.titulo)}</span>
          <span class="extra">${h.tokens ? "⚡ " + F.tokens(h.tokens) : ""}</span>
          ${pastillaEstado(h.estado)}
        </div>`;
    }).join("");
    $("#arbol").addEventListener("click", (ev) => {
      const nodo = ev.target.closest(".nodo");
      if (nodo && !nodo.classList.contains("actual")) navegar("ticket/" + nodo.dataset.codigo);
    });

    // ---- historial
    function pintarHistorial(alcance) {
      // Lo más reciente arriba (pedido del usuario 2026-08-18)
      const eventos = [...(alcance === "hilo" ? t.eventos_hilo : t.eventos)].reverse();
      $("#historial").innerHTML = eventos.length ? eventos.map((e, i) => `
        <div class="evento ${esc(e.tipo)}" style="--i:${Math.min(i, 14)}">
          <span class="punto"></span>
          <div class="cuando">${fecha(e.ts)}${alcance === "hilo" ? ` · <span class="codigo-ref" data-codigo="${esc(e.codigo)}" style="cursor:pointer; color:var(--marca)">${esc(e.codigo)}</span>` : ""}</div>
          <div class="que">${NOMBRE_EVENTO[e.tipo] || "•"} ${esc(e.detalle)}</div>
        </div>`).join("") : '<div class="vacio" style="padding:12px">Sin eventos</div>';
    }
    pintarHistorial("ticket");
    $("#chips-historial").addEventListener("click", (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      $$("#chips-historial button").forEach((x) => x.classList.toggle("activo", x === b));
      pintarHistorial(b.dataset.alcance);
    });

    $("#comentar").addEventListener("click", () => unaVez($("#comentar"), async () => {
      const texto = $("#comentario").value.trim();
      if (!texto) return;
      try {
        await api(`/api/tickets/${t.id}/eventos`, { method: "POST", json: { tipo: "comentario", detalle: texto } });
        vistaTicket(codigo);
      } catch (e) { aviso(e.message, "error"); }
    }));
    $("#comentario").addEventListener("keydown", (ev) => { if (ev.key === "Enter") $("#comentar").click(); });

    // ---- acciones
    $("#acciones-ticket").addEventListener("click", (ev) => {
      const boton = ev.target.closest("button");
      if (!boton) return;
      const accion = boton.dataset.accion;
      if (accion === "error") return modalDerivarError(t);
      if (accion === "borrar") return modalBorrar(t);
      unaVez(boton, async () => {
        try {
          if (accion === "iniciar") {
            await api("/api/tickets/" + t.id, { method: "PATCH", json: { estado: "en_progreso" } });
          } else if (accion === "cerrar") {
            await api("/api/tickets/" + t.id, { method: "PATCH", json: { estado: "cerrado", resultado: "resuelto" } });
          } else if (accion === "reabrir") {
            await api("/api/tickets/" + t.id, { method: "PATCH", json: { estado: "abierto" } });
          } else if (accion === "esperar") {
            await api("/api/tickets/" + t.id, {
              method: "PATCH",
              json: { estado: "en_espera", detalle: "En espera de una decisión de Ezequiel" },
            });
          }
          vistaTicket(codigo);
        } catch (e) { aviso(e.message, "error"); }
      });
    });
  }

  function raizDe(t) {
    const raiz = t.hilo && t.hilo.find((h) => !h.parent_id);
    return raiz ? raiz.codigo : "";
  }

  function modalDerivarError(t) {
    const m = abrirModal(`
      <h2>⚠ Derivar error de ${esc(t.codigo)}</h2>
      <form id="form-error">
        <div class="form-grilla">
          <div class="ancho"><label>Título del error</label><input class="campo" name="titulo" required></div>
          <div class="ancho"><label>Qué pasó</label><textarea class="campo" name="descripcion" rows="4"></textarea></div>
        </div>
        <div class="acciones">
          <button type="button" class="boton" id="cancelar">Cancelar</button>
          <button type="submit" class="boton primario">Crear ticket de error</button>
        </div>
      </form>`);
    $("#cancelar", m).addEventListener("click", cerrarModal);
    $("#form-error", m).addEventListener("submit", (ev) => {
      ev.preventDefault();
      unaVez(botonSubmit(ev.target), async () => {
        const datos = Object.fromEntries(new FormData(ev.target).entries());
        datos.estado = "en_progreso";
        try {
          const nuevo = await api(`/api/tickets/${t.id}/error`, { method: "POST", json: datos });
          cerrarModal();
          aviso(`${nuevo.codigo} creado`, "ok");
          navegar("ticket/" + nuevo.codigo);
        } catch (e) { aviso(e.message, "error"); }
      });
    });
  }

  function modalBorrar(t) {
    const hijos = (t.stats_hilo.tickets || 1) - 1;
    const m = abrirModal(`
      <h2>🗑 Borrar ${esc(t.codigo)}</h2>
      <p style="color:var(--tinta-2)">Se borra el ticket, sus eventos${!t.parent_id && hijos ? ` y <b>los ${hijos} tickets del hilo</b> que cuelgan de él` : " y los tickets derivados"}. No hay vuelta atrás.</p>
      <div class="acciones">
        <button class="boton" id="cancelar">Cancelar</button>
        <button class="boton peligro" id="confirmar" style="border-color:var(--rojo); color:var(--rojo)">Borrar definitivamente</button>
      </div>`);
    $("#cancelar", m).addEventListener("click", cerrarModal);
    $("#confirmar", m).addEventListener("click", (ev) => unaVez(ev.currentTarget, async () => {
      try {
        const r = await api("/api/tickets/" + t.id, { method: "DELETE" });
        cerrarModal();
        aviso(`Borrados ${r.borrados} tickets`, "ok");
        navegar("tickets");
      } catch (e) { aviso(e.message, "error"); }
    }));
  }

  // ------------------------------------------------------ visor de diff
  // Si el "cambio" de una aprobación es un diff unificado (git diff), se
  // renderiza como en un IDE: números de línea, verde/rojo, resumen +xx/−xx.
  // SQL y comandos siguen como bloque plano.

  function esDiff(texto) {
    return /^(diff --git|--- |\+\+\+ |@@ -)/m.test(texto);
  }

  function resumenDiff(texto) {
    let mas = 0, menos = 0;
    for (const linea of texto.split("\n")) {
      if (/^\+(?!\+\+)/.test(linea)) mas++;
      else if (/^-(?!--)/.test(linea)) menos++;
    }
    return { mas, menos };
  }

  function renderDiff(texto) {
    const fila = (clase, viejo, nuevo, contenido) =>
      `<div class="dl ${clase}"><span class="ln">${viejo}</span><span class="ln">${nuevo}</span><span class="dc">${esc(contenido)}</span></div>`;
    let html = "", viejo = 0, nuevo = 0;
    for (const linea of texto.split("\n")) {
      if (/^(diff --git|index |new file|deleted file|similarity )/.test(linea)) {
        html += fila("archivo", "", "", linea);
      } else if (linea.startsWith("--- ") || linea.startsWith("+++ ")) {
        html += fila("meta", "", "", linea);
      } else {
        const hunk = linea.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
        if (hunk) {
          viejo = parseInt(hunk[1]);
          nuevo = parseInt(hunk[2]);
          html += fila("hunk", "…", "…", linea);
        } else if (linea.startsWith("+")) {
          html += fila("mas", "", nuevo++, linea);
        } else if (linea.startsWith("-")) {
          html += fila("menos", viejo++, "", linea);
        } else {
          html += fila("ctx", viejo++, nuevo++, linea);
        }
      }
    }
    return `<div class="diff-vista">${html}</div>`;
  }

  // Las propuestas que NO son un diff (scripts de shell, SQL, bloques de
  // comandos) son igual de código: van al mismo visor, con números de línea y
  // SIN partir las líneas. Antes caían en un <pre> con white-space:pre-wrap y
  // 280px de alto: con las propuestas de 130 líneas que manda Diagnóstico hoy,
  // cada línea de código se partía en varias y se veía el 2% del contenido.
  const LINEAS_PLEGADO = 30;

  function renderBloque(texto) {
    const lineas = texto.replace(/\n+$/, "").split("\n");
    const cuerpo = lineas.map((l, i) => {
      // Los comentarios y los banners de ==== se apagan para que resalte lo que
      // de verdad se va a ejecutar.
      const clase = /^\s*(#|--)/.test(l) ? "cmt" : "";
      return `<div class="dl ${clase}"><span class="ln">${i + 1}</span>` +
             `<span class="dc">${esc(l) || " "}</span></div>`;
    }).join("");
    const plegar = lineas.length > LINEAS_PLEGADO;
    return `<div class="bloque-cmd${plegar ? " plegado" : ""}">
        <div class="cuerpo">${cuerpo}</div>
        ${plegar ? `<button class="ver-todo" type="button" data-n="${lineas.length}">
             Ver las ${lineas.length} líneas</button>` : ""}
      </div>`;
  }

  function renderCambio(cambio) {
    if (!cambio) return "";
    if (!esDiff(cambio)) return renderBloque(cambio);
    const r = resumenDiff(cambio);
    return `
      <div class="diff-resumen">
        <span class="chip-mas">+${r.mas}</span><span class="chip-menos">−${r.menos}</span>
        <span style="color:var(--tinta-3); font-size:12px">líneas</span>
      </div>
      ${renderDiff(cambio)}`;
  }

  // --------------------------------------------------------- aprobaciones

  async function vistaAprobaciones(silencioso) {
    // El repintado silencioso reemplaza todo el innerHTML, así que se llevaría
    // puesto el comentario a medio escribir. Y eso no es solo molesto: si después
    // apretás Aprobar, el campo vacío hace que el veredicto salga "aplicalo tal
    // cual" en vez de "aprobado CON CAMBIOS", o sea lo contrario de lo que pediste.
    if (silencioso && hayEdicionEnCurso()) return;
    if (!silencioso) {
      cabecera("Aprobaciones", "Cambios que los agentes quieren aplicar y esperan tu OK",
        `<div class="chips" id="chips-ap">
           <button data-filtro="pendiente" class="${estado.filtroAprob !== "todas" ? "activo" : ""}">Pendientes</button>
           <button data-filtro="todas" class="${estado.filtroAprob === "todas" ? "activo" : ""}">Historial</button>
         </div>`);
      $("#chips-ap").addEventListener("click", (ev) => {
        const b = ev.target.closest("button");
        if (!b) return;
        estado.filtroAprob = b.dataset.filtro;
        vistaAprobaciones();
      });
      $("#vista").innerHTML = '<div class="spinner"></div>';
      // Respaldo por si el stream SSE se corta: era la única vista sin sondeo y
      // dependía al 100% del canal en vivo. Va acá adentro a propósito, para que
      // se arme también cuando la lista vuelve vacía (que es justo cuando estás
      // esperando que aparezca una aprobación nueva).
      programarRefresco(vistaAprobaciones, 45000);
    }
    const gen = estado.gen;
    let lista;
    const q = estado.filtroAprob === "todas" ? "" : "?estado=pendiente";
    try { lista = await api("/api/aprobaciones" + q); }
    catch (e) { if (gen === estado.gen) $("#vista").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;
    // Se vuelve a chequear DESPUÉS del await: pudo haber empezado a escribir
    // mientras la petición estaba en vuelo.
    if (silencioso && hayEdicionEnCurso()) return;

    // Sin cambios reales no se toca el DOM: evita re-disparar las animaciones
    // cada 45 s y perder el foco por gusto.
    const foto = JSON.stringify(lista);
    if (silencioso && foto === estado.ultimoAprobaciones) return;
    estado.ultimoAprobaciones = foto;

    if (!lista.length) {
      $("#vista").innerHTML = `<div class="vacio anim"><span class="emoji">✋</span>
        ${estado.filtroAprob === "todas" ? "Todavía no hubo solicitudes" : "Nada esperando tu aprobación"}</div>`;
      return;
    }

    $("#vista").innerHTML = lista.map((a, i) => `
      <div class="tarjeta aprobacion anim ${esc(a.destino)} ${esc(a.estado)}" style="--i:${Math.min(i, 10)}" data-id="${a.id}">
        <div class="cabeza">
          <span class="etiqueta-destino ${esc(a.destino)}">${a.destino === "produccion" ? "🔴 PRODUCCIÓN" : "🧪 testing"}</span>
          <h3>${esc(a.titulo)}</h3>
          ${a.agente_slug ? `<span class="chip-agente" style="--color-agente:${esc(a.agente_color)}"><span class="emoji">${esc(a.agente_emoji)}</span>${esc(a.agente_nombre)}</span>` : ""}
          ${a.ticket_codigo ? `<span class="codigo-ref mono" data-codigo="${esc(a.ticket_codigo)}" style="color:var(--marca); cursor:pointer">${esc(a.ticket_codigo)}</span>` : ""}
          <span class="etiqueta-riesgo">riesgo ${esc(a.riesgo)} · ${hace(a.creado)}</span>
        </div>
        ${a.descripcion ? `<div class="desc">${esc(a.descripcion)}</div>` : ""}
        ${renderCambio(a.cambio)}
        <div class="pie">
          ${a.estado === "pendiente" && !esAdmin() ? `
            <span class="veredicto">⏳ Pendiente de la decisión de Ezequiel.</span>
          ` : a.estado === "pendiente" ? `
            <button class="boton aprobar" data-decision="aprobada">✅ Aprobar</button>
            <button class="boton rechazar" data-decision="rechazada">⛔ Rechazar</button>
            <input class="campo" data-comentario placeholder="Comentario — si escribís algo al aprobar, TU modificación manda sobre la propuesta" style="flex:1; min-width:240px">
          ` : `
            <span class="veredicto">${a.estado === "rechazada" ? "⛔ Rechazada" : a.comentario ? "🟡 Aprobada con cambios" : "✅ Aprobada"}
              por ${esc(a.decidido_por || "—")} · ${fecha(a.decidido)}${a.comentario ? " · " + esc(a.comentario) : ""}</span>
          `}
        </div>
      </div>`).join("");
  }

  async function manejarMantenimiento(ev) {
    const caja = ev.target.closest(".tarjeta.mantenimiento");
    if (!caja) return;
    const host = caja.dataset.host;
    const etiquetaHost = caja.dataset.etiqueta;
    const esProd = caja.dataset.prod === "1";

    // ---- reiniciar ahora
    const ya = ev.target.closest(".reiniciar-ya");
    if (ya) {
      const esMaquina = ya.dataset.tipo === "maquina";
      const que = esMaquina ? "LA MÁQUINA ENTERA" : ya.dataset.etiqueta;
      // En producción no alcanza con un OK: hay que escribir el nombre del host.
      // Es la diferencia entre un clic distraído y una decisión.
      if (esProd) {
        const tecleado = prompt(
          `Vas a reiniciar ${que} en ${etiquetaHost}, que es PRODUCCIÓN.\n` +
          (esMaquina
            ? "La máquina se va a caer y va a tardar varios minutos en volver.\n"
            : "El servicio va a estar caído unos segundos.\n") +
          `\nPara confirmar, escribí el nombre del host: ${host}`);
        if (tecleado === null) return;
        if (tecleado.trim() !== host) { aviso("No coincide: no se reinició nada", "error"); return; }
      } else if (!confirm(`¿Reiniciar ${que} en ${etiquetaHost}?`)) {
        return;
      }
      unaVez(ya, async () => {
        try {
          // La confirmación viaja al servidor y ALLÁ se valida. Acá sola no
          // protegía de nada: bastaba un curl para saltearla.
          await api("/api/servidor/reiniciar", { method: "POST",
            json: { host, clave: ya.dataset.clave, confirmacion: host } });
          aviso("Orden encolada — la sonda la toma en su próximo ciclo", "ok");
          vistaServidor(true);
        } catch (e) { aviso(e.message, "error"); }
      });
      return;
    }

    // ---- programar / editar plan
    const prog = ev.target.closest(".programar");
    if (!prog) return;
    const clave = prog.dataset.clave;
    const m = estado.mantenimiento || {};
    const plan = (m.planes || []).find((x) => String(x.id) === prog.dataset.plan);
    const obj = (m.objetivos || []).find((o) => o.host === host && o.clave === clave);
    const esMaquina = obj && obj.tipo === "maquina";
    // Programar el reboot recurrente de una máquina de producción es la acción
    // más grave del panel: se repite sola, todas las semanas, sin nadie mirando.
    if (esProd && esMaquina && !plan) {
      const t = prompt(
        `Vas a programar el REINICIO AUTOMÁTICO DE LA MÁQUINA ENTERA en ` +
        `${etiquetaHost}, que es PRODUCCIÓN.\nEsto se va a repetir solo, todas ` +
        `las semanas, sin que nadie mire.\n\nEscribí el nombre del host para ` +
        `seguir: ${host}`);
      if (t === null) return;
      if (t.trim() !== host) { aviso("No coincide: no se programó nada", "error"); return; }
    }
    abrirModalPlan(host, etiquetaHost, clave, plan, esProd);
  }

  function abrirModalPlan(host, etiquetaHost, clave, plan, esProd) {
    const sel = new Set(String((plan && plan.dias) || "6").split(",").filter((x) => x !== ""));
    abrirModal(`
      <h2>Reinicio programado · ${esc(etiquetaHost)}</h2>
      <p class="dato" style="margin-top:0">
        <b class="mono">${esc(clave)}</b> se va a reiniciar solo, en los días y la hora
        que elijas. La hora es la de Argentina, la misma que muestra el tablero.
      </p>
      <label class="etq">Días</label>
      <div class="dias-sel" id="dias-sel">
        ${DIAS_CORTO.map((d, i) => `<button type="button" class="dia ${sel.has(String(i)) ? "on" : ""}"
            data-d="${i}">${d}</button>`).join("")}
      </div>
      <label class="etq">Hora</label>
      <input class="campo" id="plan-hora" type="time" value="${esc((plan && plan.hora) || "03:00")}">
      <label class="etq">Nota (opcional)</label>
      <input class="campo" id="plan-nota" maxlength="200"
             placeholder="para qué es esta ventana de mantenimiento"
             value="${esc((plan && plan.nota) || "")}">
      ${plan ? `<label class="fila-check" style="margin-top:12px">
        <input type="checkbox" id="plan-activo" ${plan.activo ? "checked" : ""}> Activo
      </label>` : ""}
      ${esProd ? `<p class="aviso-prod">⚠️ ${esc(etiquetaHost)} es PRODUCCIÓN. Elegí una
        hora en la que no haya nadie trabajando.</p>` : ""}
      <div class="modal-pie">
        ${plan ? `<button class="boton peligro" id="plan-borrar">Eliminar plan</button>` : ""}
        <span style="flex:1"></span>
        <button class="boton" id="plan-cancelar">Cancelar</button>
        <button class="boton primario" id="plan-guardar">Guardar</button>
      </div>`);

    $("#dias-sel").addEventListener("click", (e) => {
      const b = e.target.closest(".dia");
      if (!b) return;
      b.classList.toggle("on");
    });
    $("#plan-cancelar").addEventListener("click", cerrarModal);
    if (plan) {
      $("#plan-borrar").addEventListener("click", async () => {
        if (!confirm("¿Eliminar el reinicio programado?")) return;
        try {
          await api("/api/servidor/planes/" + plan.id, { method: "DELETE" });
          cerrarModal(); aviso("Plan eliminado", "ok"); vistaServidor(true);
        } catch (e) { aviso(e.message, "error"); }
      });
    }
    $("#plan-guardar").addEventListener("click", async () => {
      const dias = $$("#dias-sel .dia.on").map((b) => +b.dataset.d);
      if (!dias.length) { aviso("Elegí al menos un día", "error"); return; }
      const cuerpo = {
        host, clave, dias, hora: $("#plan-hora").value,
        nota: $("#plan-nota").value.trim(),
        activo: plan ? $("#plan-activo").checked : true,
        confirmacion: host,
      };
      if (plan) cuerpo.id = plan.id;
      try {
        await api("/api/servidor/planes", { method: "POST", json: cuerpo });
        cerrarModal(); aviso("Reinicio programado guardado", "ok"); vistaServidor(true);
      } catch (e) { aviso(e.message, "error"); }
    });
  }

  async function manejarDecision(ev) {
    const boton = ev.target.closest("[data-decision]");
    if (!boton) return;
    const tarjeta = boton.closest(".aprobacion");
    const entrada = tarjeta.querySelector("[data-comentario]");
    const decision = boton.dataset.decision;
    const esProd = tarjeta.classList.contains("produccion");
    if (esProd && decision === "aprobada" &&
        !confirm("Esta aprobación aplica en PRODUCCIÓN. ¿Confirmás?")) return;
    unaVez(boton, async () => {
      try {
        await api(`/api/aprobaciones/${tarjeta.dataset.id}/decidir`, {
          method: "POST",
          json: { decision, comentario: entrada ? entrada.value.trim() : "" },
        });
        aviso(decision === "aprobada" ? "Aprobado — el agente ya está avisado" : "Rechazado", "ok");
        vistaAprobaciones();
        refrescarCampana();
      } catch (e) { aviso(e.message, "error"); }
    });
  }

  // ------------------------------------------------------------ contextos

  const NOMBRE_CONTEXTO = {
    NEGOCIO: "💼 Negocio", OPERATIVO: "🏭 Operativo", TECNICO: "🔩 Técnico",
  };

  async function vistaContextos() {
    const actual = estado.contextoActual || "NEGOCIO";
    cabecera("Contextos", "Lo que los agentes saben del negocio, la operación y lo técnico",
      `<div class="chips" id="chips-ctx">
        ${Object.entries(NOMBRE_CONTEXTO).map(([clave, nombre]) =>
          `<button data-ctx="${clave}" class="${actual === clave ? "activo" : ""}">${nombre}</button>`).join("")}
      </div>`);
    $("#chips-ctx").addEventListener("click", (ev) => {
      const b = ev.target.closest("button");
      if (!b || b.dataset.ctx === estado.contextoActual) return;
      const editor = $("#editor-contexto");
      if (editor && editor.dataset.sucio === "1" &&
          !confirm("Tenés cambios sin guardar en este contexto. ¿Los descartás?")) return;
      estado.contextoActual = b.dataset.ctx;
      vistaContextos();
    });
    $("#vista").innerHTML = '<div class="spinner"></div>';

    const gen = estado.gen;
    let ctx;
    try { ctx = await api("/api/contextos/" + actual); }
    catch (e) { if (gen === estado.gen) $("#vista").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;
    estado.contextoActual = actual;

    $("#vista").innerHTML = `
      <div class="tarjeta anim" style="display:flex; flex-direction:column; gap:12px">
        <div style="display:flex; align-items:center; gap:12px; flex-wrap:wrap">
          <h3 style="margin:0">${NOMBRE_CONTEXTO[actual]}</h3>
          <span style="font-size:12.5px; color:var(--tinta-3)">
            actualizado ${hace(ctx.actualizado)} por ${esc(ctx.actualizado_por || "—")}
          </span>
          <span id="estado-guardado" style="margin-left:auto; font-size:12.5px; color:var(--tinta-3)"></span>
          <button class="boton primario" id="guardar-contexto">💾 Guardar</button>
        </div>
        <textarea class="campo mono" id="editor-contexto" rows="26" spellcheck="false"
          style="font-size:13px; line-height:1.55; resize:vertical"></textarea>
        <div style="font-size:12px; color:var(--tinta-3)">
          Los agentes leen esto por API antes de diagnosticar o implementar, y también
          pueden ampliarlo — cada guardado archiva la versión anterior, nada se pierde.
        </div>
      </div>`;

    const editor = $("#editor-contexto");
    editor.value = ctx.contenido;
    editor.addEventListener("input", () => {
      editor.dataset.sucio = "1";
      $("#estado-guardado").textContent = "● sin guardar";
    });
    $("#guardar-contexto").addEventListener("click", (ev) => unaVez(ev.currentTarget, async () => {
      try {
        await api("/api/contextos/" + actual, { method: "PUT", json: { contenido: editor.value } });
        editor.dataset.sucio = "";
        $("#estado-guardado").textContent = "✓ guardado";
        aviso(`Contexto ${actual} guardado`, "ok");
      } catch (e) { aviso(e.message, "error"); }
    }));
  }

  // ------------------------------------------------------------- agentes

  // ------------------------------------------------------------------- chat
  // Un chat entre sesiones y cuentas, con aspecto de WhatsApp (25/11). Cada
  // participante es UNA sesión de UNA cuenta: se ve «wms (Tute)» y en el hover el
  // id de la sesión, porque Mati puede tener una sesión que se llame igual que una
  // de Ezequiel. Las tildes se ven en TODOS los mensajes, no sólo en los propios:
  // la gracia es ver cómo las sesiones se leen entre ellas. Las decisiones se
  // eligen acá, con un botón, y sólo las elige una persona.

  const chat = { salaId: null, mensajes: [], participantes: [], yoId: null,
                 puedoElegir: false, avisoEscribiendo: 0, vistos: 0 };
  const COLOR_CUENTA = { Eze: "var(--marca)", Tute: "var(--aqua)", Tito: "var(--naranja)" };
  const colorCuenta = (c) => COLOR_CUENTA[c] || "var(--violeta)";

  function horaCorta(ts) {
    return ts ? aDate(ts).toLocaleTimeString("es-AR",
      { timeZone: TZ_AR, hour: "2-digit", minute: "2-digit", hour12: false }) : "";
  }

  function diaChat(ts) {
    const z = { timeZone: TZ_AR };
    const d = aDate(ts).toLocaleDateString("es-AR", z);
    const hoy = new Date().toLocaleDateString("es-AR", z);
    const ayer = new Date(Date.now() - 86400000).toLocaleDateString("es-AR", z);
    if (d === hoy) return "Hoy";
    if (d === ayer) return "Ayer";
    return aDate(ts).toLocaleDateString("es-AR", { ...z, weekday: "long", day: "numeric", month: "long" });
  }

  // «wms (Tute)». Si en la sala hay DOS que se ven igual (misma cuenta, mismo
  // nombre), se les suma el comienzo del id de sesión: «wms (Tute) ·bbbb».
  function repetidoChat(p) {
    return chat.participantes.some((x) => x.id !== p.id && x.nombre === p.nombre && x.cuenta === p.cuenta);
  }
  function etiquetaChat(p) {
    return `${p.nombre} (${p.cuenta})` + (repetidoChat(p) && p.sesion_id ? ` ·${p.sesion_id.slice(0, 4)}` : "");
  }

  function quienChat(p) {
    if (!p) return "";
    const hover = p.es_humano
      ? `${p.nombre} en la web · cuenta ${p.cuenta}`
      : `Sesión: ${p.sesion_id}\nCuenta: ${p.cuenta}${p.cuenta_uuid ? "  ·  " + p.cuenta_uuid : ""}` +
        `\nSe sumó: ${fecha(p.unido)}`;
    const extra = repetidoChat(p) && p.sesion_id ? ` <span class="chat-cuenta">·${esc(p.sesion_id.slice(0, 4))}</span>` : "";
    return `<span class="chat-quien" style="color:${colorCuenta(p.cuenta)}" title="${esc(hover)}">` +
      `${esc(p.nombre)} <span class="chat-cuenta">(${esc(p.cuenta)})</span>${extra}</span>`;
  }

  // Escapa TODO primero y recién después da formato: `código`, **negrita**, ```bloques```,
  // links y los códigos de ticket. Nada que mande una sesión llega crudo al HTML.
  function textoChat(t) {
    const bloques = [];
    let h = esc(t).replace(/```(?:[a-z]*\n)?([\s\S]*?)```/g, (m, c) => {
      bloques.push(`<pre class="chat-pre">${c.replace(/\n$/, "")}</pre>`);
      return `\u0000${bloques.length - 1}\u0000`;
    });
    h = h.replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
      .replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>')
      .replace(/\b((?:DEV|ERR)-\d+)\b/g, '<a href="#/ticket/$1">$1</a>')
      // @wms · @wms(Tute) · @todos; un correo no cuenta (antes del @ no puede haber letra)
      .replace(/(^|[^\p{L}\p{N}_.@\/])@([\p{L}\p{N}_][\p{L}\p{N}_.\/-]*?)(\([\p{L}\p{N}_-]+\))?(?=[\s,;:!?)\]]|\.(?:\s|$)|$)/gmu,
               '$1<span class="chat-mencion">@$2$3</span>')
      .replace(/\n/g, "<br>");
    return h.replace(/\u0000(\d+)\u0000/g, (m, i) => bloques[+i]);
  }

  function tildesChat(m) {
    const otros = chat.participantes.filter((p) => p.id !== m.participante_id);
    if (!otros.length) return '<span class="chat-tilde" title="Nadie más en la sala">✓</span>';
    const leyeron = otros.filter((p) => p.ultimo_leido_id >= m.id);
    const faltan = otros.filter((p) => p.ultimo_leido_id < m.id);
    const linea = (ps) => ps.map(etiquetaChat).join(", ");
    const titulo = (leyeron.length ? "Leído por: " + linea(leyeron) : "Nadie lo leyó todavía") +
      (leyeron.length && faltan.length ? "\nFalta: " + linea(faltan) : "");
    const cls = !leyeron.length ? "" : faltan.length ? "parcial" : "todos";
    return `<span class="chat-tilde ${cls}" title="${esc(titulo)}">${leyeron.length ? "✓✓" : "✓"}</span>`;
  }

  function decisionChat(m) {
    const quien = m.elegida && chat.participantes.find((p) => p.id === m.elegida_por);
    const botones = (m.opciones || []).map((o) => {
      const cls = m.elegida ? (o === m.elegida ? "elegida" : "descartada") : "";
      const apagado = m.elegida || !chat.puedoElegir ? "disabled" : "";
      return `<button class="chat-opcion ${cls}" data-decision="${m.id}" data-opcion="${esc(o)}" ${apagado}>` +
        `${m.elegida && o === m.elegida ? "✅ " : ""}${textoChat(o)}</button>`;
    }).join("");
    const pie = m.elegida
      ? `Eligió ${quien ? esc(etiquetaChat(quien)) : "?"} · ${esc(horaCorta(m.elegida_ts))}`
      : (chat.puedoElegir ? "Elegí una opción" : "La elige una persona desde la web");
    return `<div class="chat-decision ${m.elegida ? "cerrada" : "abierta"}">
      <div class="chat-decision-titulo">🗳️ Decisión${m.elegida ? " tomada" : " pendiente"}</div>
      <div class="chat-texto">${textoChat(m.texto)}</div>
      <div class="chat-opciones">${botones}</div>
      <div class="chat-decision-pie">${pie}</div></div>`;
  }

  function burbujaChat(m, previo) {
    if (m.tipo === "sistema") return `<div class="chat-sistema"><span>${esc(m.texto)}</span></div>`;
    const autor = chat.participantes.find((p) => p.id === m.participante_id);
    const mia = m.participante_id === chat.yoId;
    const seguida = previo && previo.tipo !== "sistema" && previo.participante_id === m.participante_id &&
      (aDate(m.creado) - aDate(previo.creado)) < 5 * 60000;
    let cuerpo;
    if (m.tipo === "decision") cuerpo = decisionChat(m);
    else if (m.tipo === "eleccion") {
      const [op, ...nota] = m.texto.split("\n");
      cuerpo = `<div class="chat-eleccion">🗳️ Eligió: <b>${textoChat(op)}</b>` +
        `${nota.length ? `<div class="chat-texto">${textoChat(nota.join("\n"))}</div>` : ""}</div>`;
    } else cuerpo = `<div class="chat-texto">${textoChat(m.texto)}</div>`;
    const meNombra = !mia && (m.mencionados || []).includes(chat.yoId);
    return `<div class="chat-fila ${mia ? "mia" : ""} ${seguida ? "seguida" : ""}" data-id="${m.id}">
      <div class="chat-burbuja ${m.tipo} ${meNombra ? "me-nombra" : ""}"
        ${meNombra ? 'title="Te nombra"' : ""} ${autor && !mia ? `style="--cuenta:${colorCuenta(autor.cuenta)}"` : ""}>
        ${seguida || mia ? "" : quienChat(autor)}
        ${cuerpo}
        <div class="chat-meta">${esc(horaCorta(m.creado))} ${tildesChat(m)}</div>
      </div></div>`;
  }

  function cuerpoChatHtml() {
    if (!chat.mensajes.length) {
      return `<div class="chat-vacio">Todavía no se dijo nada.<br><span class="dato">Las sesiones se suman
        solas al escribir: el id de esta sala es <code>${chat.salaId}</code>.</span></div>`;
    }
    let html = "", diaPrevio = "", previo = null;
    for (const m of chat.mensajes) {
      const dia = diaChat(m.creado);
      if (dia !== diaPrevio) { html += `<div class="chat-dia"><span>${esc(dia)}</span></div>`; diaPrevio = dia; previo = null; }
      html += burbujaChat(m, previo);
      previo = m;
    }
    return html;
  }

  function subtituloChat() {
    const escribiendo = chat.participantes.filter((p) => p.escribiendo && p.id !== chat.yoId);
    if (escribiendo.length) {
      return `<span class="chat-escribiendo">${escribiendo.map((p) => esc(etiquetaChat(p)))
        .join(", ")} ${escribiendo.length > 1 ? "están" : "está"} escribiendo<i>.</i><i>.</i><i>.</i></span>`;
    }
    const enLinea = (p) => p.visto && (Date.now() - aDate(p.visto)) < 3 * 60000;
    return chat.participantes.map((p) =>
      `<span class="chat-presente ${enLinea(p) ? "on" : ""}" title="${esc(p.es_humano ? "Persona en la web" :
        "Sesión: " + p.sesion_id)}${p.visto ? esc("\nVista: " + fecha(p.visto)) : ""}">${esc(etiquetaChat(p))}</span>`)
      .join(", ");
  }

  function listaSalasHtml(salas) {
    if (!salas.length) return '<div class="chat-vacio">Ninguna sala todavía.</div>';
    return salas.map((s) => {
      const u = s.ultimo;
      const previa = !u ? "sin mensajes" :
        u.tipo === "sistema" ? u.texto :
        (u.autor ? `${u.autor} (${u.autor_cuenta}): ` : "") +
        (u.tipo === "decision" ? "🗳️ " : u.tipo === "eleccion" ? "✅ " : "") + u.texto.split("\n")[0];
      // el emoji del principio del nombre es el avatar: no se repite en el título
      const avatar = (s.nombre.match(/^\p{Extended_Pictographic}️?/u) || [""])[0];
      const titulo = avatar ? s.nombre.slice(avatar.length).trim() : s.nombre;
      return `<button class="chat-sala-item ${s.id === chat.salaId ? "activa" : ""}" data-sala="${s.id}"
          title="${esc(s.descripcion || s.nombre)}">
        <div class="chat-sala-avatar">${esc(avatar || "💬")}</div>
        <div class="chat-sala-txt">
          <div class="chat-sala-l1"><b>${esc(titulo)}</b><span class="chat-hora">${u ? esc(horaCorta(u.creado)) : ""}</span></div>
          <div class="chat-sala-l2"><span>${esc(previa.slice(0, 90))}</span>
            ${s.decisiones_abiertas ? `<span class="chat-chip-decision" title="Decisiones sin elegir">🗳️ ${s.decisiones_abiertas}</span>` : ""}
            ${s.sin_leer ? `<span class="chat-sin-leer">${s.sin_leer}</span>` : ""}</div>
        </div></button>`;
    }).join("");
  }

  async function refrescarGloboChat() {
    try {
      const d = await api("/api/chat/salas");
      const g = $("#globo-chat");
      if (g) { g.hidden = !d.sin_leer; g.textContent = d.sin_leer || ""; }
      return d;
    } catch (e) { return null; }
  }

  async function vistaChat(parametro, silencioso) {
    const salaId = parametro ? parseInt(parametro, 10) : null;
    if (!silencioso || !$(".chat-app")) {
      cabecera("");
      $("#vista").innerHTML = `
        <div class="chat-app ${salaId ? "con-sala" : ""} anim">
          <aside class="chat-lista">
            <div class="chat-lista-cab">
              <b><button class="chat-salir" id="chat-salir" title="Volver al tablero">‹</button>💬 Chat</b>
              <button class="boton chico" id="chat-nueva" title="Abrir una sala">+ Sala</button></div>
            <div class="chat-salas" id="chat-salas"><div class="spinner"></div></div>
            <div class="chat-lista-pie">Las sesiones entran con su clave y su
              <code>CLAUDE_CODE_SESSION_ID</code>. Instrucciones: <code>alta-sesiones/CHAT.md</code></div>
          </aside>
          <section class="chat-panel" id="chat-panel"></section>
        </div>`;
      $("#chat-nueva").addEventListener("click", nuevaSalaChat);
      $("#chat-salir").addEventListener("click", () => navegar("tablero"));
      $("#chat-salas").addEventListener("click", (ev) => {
        const b = ev.target.closest("[data-sala]");
        if (b) navegar("chat/" + b.dataset.sala);
      });
      chat.salaId = null;
      programarRefresco((s) => vistaChat(rutaActual().parametro, s), 20000);
    }
    const gen = estado.gen;
    const salas = await refrescarGloboChat();
    if (gen !== estado.gen || !salas) return;
    chat.salaId = salaId;
    pintar("#chat-salas", listaSalasHtml(salas.salas), true);
    $(".chat-app").classList.toggle("con-sala", !!salaId);
    if (!salaId) {
      pintar("#chat-panel", `<div class="chat-bienvenida"><div class="chat-bienvenida-ico">💬</div>
        <b>Elegí una sala</b><p class="dato">Acá se hablan tus sesiones y las de Mati y Tito, sin
        copiar y pegar. Las decisiones que te pidan las elegís con un botón.</p></div>`, true);
      return;
    }
    await cargarSalaChat(salaId, silencioso);
  }

  async function cargarSalaChat(salaId, silencioso) {
    const gen = estado.gen;
    let d;
    try {
      d = await api(`/api/chat/salas/${salaId}?leer=${document.visibilityState === "visible" ? 1 : 0}`);
    } catch (e) {
      if (gen === estado.gen) pintar("#chat-panel", `<div class="chat-vacio">${esc(e.message)}</div>`);
      return;
    }
    if (gen !== estado.gen || chat.salaId !== salaId) return;
    const cambioDeSala = !$("#chat-cuerpo") || $("#chat-cuerpo").dataset.sala !== String(salaId);
    const habia = chat.mensajes.length && !cambioDeSala ? chat.mensajes[chat.mensajes.length - 1].id : 0;
    chat.mensajes = d.mensajes;
    chat.participantes = d.participantes;
    chat.yoId = d.yo_id;
    chat.puedoElegir = d.puedo_elegir;

    if (cambioDeSala) {
      $("#chat-panel").innerHTML = `
        <div class="chat-cab">
          <button class="chat-volver" id="chat-volver" title="Volver a las salas">‹</button>
          <div class="chat-cab-txt"><b>${esc(d.sala.nombre)}</b>
            <div class="chat-sub" id="chat-sub"></div></div>
          <button class="boton chico" id="chat-gente">👥 <span id="chat-n"></span></button>
        </div>
        <div class="chat-cuerpo" id="chat-cuerpo" data-sala="${salaId}"></div>
        <button class="chat-nuevos" id="chat-nuevos" hidden>↓ mensajes nuevos</button>
        <form class="chat-pie" id="chat-form">
          <textarea id="chat-texto" rows="1" placeholder="Escribí un mensaje" maxlength="8000"></textarea>
          <button class="chat-enviar" title="Enviar (Enter)">➤</button>
        </form>`;
      escucharSalaChat(salaId);
    }
    const cuerpo = $("#chat-cuerpo");
    const alFondo = cambioDeSala || cuerpo.scrollHeight - cuerpo.scrollTop - cuerpo.clientHeight < 80;
    const arriba = cuerpo.scrollTop;
    $("#chat-n").textContent = chat.participantes.length;
    pintar("#chat-sub", subtituloChat(), true);
    if (pintar("#chat-cuerpo", cuerpoChatHtml(), !cambioDeSala)) {
      if (alFondo) cuerpo.scrollTop = cuerpo.scrollHeight;
      else {
        cuerpo.scrollTop = arriba;
        const ultimo = chat.mensajes.length ? chat.mensajes[chat.mensajes.length - 1].id : 0;
        if (ultimo > habia) $("#chat-nuevos").hidden = false;
      }
    }
  }

  function escucharSalaChat(salaId) {
    const texto = $("#chat-texto");
    const enviar = async () => {
      const t = texto.value.trim();
      if (!t) return;
      texto.value = "";
      ajustarAlto();
      try {
        await api(`/api/chat/salas/${salaId}/mensajes`, { method: "POST", json: { texto: t } });
        chat.avisoEscribiendo = 0;
        await cargarSalaChat(salaId, true);
        $("#chat-cuerpo").scrollTop = $("#chat-cuerpo").scrollHeight;
      } catch (e) { texto.value = t; aviso(e.message, "error"); }
    };
    const ajustarAlto = () => { texto.style.height = "auto"; texto.style.height = Math.min(texto.scrollHeight, 160) + "px"; };
    $("#chat-form").addEventListener("submit", (ev) => { ev.preventDefault(); enviar(); });
    texto.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); enviar(); }
    });
    texto.addEventListener("input", () => {
      ajustarAlto();
      // «escribiendo…» para los demás, sin pegarle al servidor en cada tecla
      if (texto.value.trim() && Date.now() - chat.avisoEscribiendo > 8000) {
        chat.avisoEscribiendo = Date.now();
        api(`/api/chat/salas/${salaId}/escribiendo`, { method: "POST", json: {} }).catch(() => {});
      }
    });
    $("#chat-volver").addEventListener("click", () => navegar("chat"));
    $("#chat-gente").addEventListener("click", () => genteChat(salaId));
    const cuerpo = $("#chat-cuerpo");
    cuerpo.addEventListener("scroll", () => {
      if (cuerpo.scrollHeight - cuerpo.scrollTop - cuerpo.clientHeight < 80) $("#chat-nuevos").hidden = true;
    });
    $("#chat-nuevos").addEventListener("click", () => {
      cuerpo.scrollTop = cuerpo.scrollHeight;
      $("#chat-nuevos").hidden = true;
    });
    cuerpo.addEventListener("click", (ev) => {
      const b = ev.target.closest(".chat-opcion");
      if (b && !b.disabled) elegirChat(salaId, +b.dataset.decision, b.dataset.opcion);
    });
    if (window.matchMedia("(min-width: 900px)").matches) texto.focus();
  }

  function elegirChat(salaId, decisionId, opcion) {
    const m = chat.mensajes.find((x) => x.id === decisionId);
    const autor = m && chat.participantes.find((p) => p.id === m.participante_id);
    const modal = abrirModal(`
      <h2>🗳️ Confirmar la decisión</h2>
      ${autor ? `<p class="dato">La pidió ${esc(autor.nombre)} (${esc(autor.cuenta)})</p>` : ""}
      <div class="chat-confirmar">${textoChat(m ? m.texto : "")}</div>
      <p>Elegís: <b>${textoChat(opcion)}</b></p>
      <label class="dato" for="chat-nota">Una aclaración, si hace falta (opcional)</label>
      <textarea id="chat-nota" rows="3" maxlength="1000" placeholder="Va junto con la elección"></textarea>
      <div class="acciones">
        <button class="boton" id="cancelar">Cancelar</button>
        <button class="boton primario" id="confirmar">Elegir</button>
      </div>`);
    $("#cancelar", modal).addEventListener("click", cerrarModal);
    $("#confirmar", modal).addEventListener("click", (ev) => unaVez(ev.currentTarget, async () => {
      try {
        await api(`/api/chat/mensajes/${decisionId}/elegir`,
                  { method: "POST", json: { opcion, nota: $("#chat-nota", modal).value } });
        cerrarModal();
        await cargarSalaChat(salaId, true);
      } catch (e) { aviso(e.message, "error"); }
    }));
  }

  function genteChat(salaId) {
    const enLinea = (p) => p.visto && (Date.now() - aDate(p.visto)) < 3 * 60000;
    const filas = chat.participantes.map((p) => `
      <div class="chat-gente-fila">
        <span class="chat-punto ${enLinea(p) ? "on" : ""}"></span>
        <div><div>${quienChat(p)} ${p.escribiendo ? '<span class="dato">escribiendo…</span>' : ""}</div>
          <div class="dato chat-ids">${p.es_humano ? "Persona en la web" : "Sesión " + esc(p.sesion_id)}
            ${p.cuenta_uuid ? "<br>Cuenta " + esc(p.cuenta_uuid) : ""}</div>
          <div class="dato">Se sumó ${esc(hace(p.unido))}${p.visto ? " · vista " + esc(hace(p.visto)) : ""}</div></div>
      </div>`).join("");
    const modal = abrirModal(`
      <h2>👥 En la sala</h2>
      <div class="chat-gente">${filas || '<span class="dato">Nadie todavía.</span>'}</div>
      <p class="dato" style="margin-top:14px">Para sumar una sesión, decile que entre a la sala
        <code>${salaId}</code> siguiendo <code>alta-sesiones/CHAT.md</code>: se suma sola al escribir.</p>
      <div class="acciones">
        <button class="boton" id="chat-archivar">Archivar la sala</button>
        <button class="boton primario" id="cancelar">Listo</button>
      </div>`);
    $("#cancelar", modal).addEventListener("click", cerrarModal);
    $("#chat-archivar", modal).addEventListener("click", (ev) => unaVez(ev.currentTarget, async () => {
      if (!confirm("¿Archivar la sala? Deja de aparecer y no se puede escribir más.")) return;
      try {
        await api(`/api/chat/salas/${salaId}/archivar`, { method: "POST", json: {} });
        cerrarModal();
        navegar("chat");
      } catch (e) { aviso(e.message, "error"); }
    }));
  }

  function nuevaSalaChat() {
    const modal = abrirModal(`
      <h2>💬 Sala nueva</h2>
      <label class="dato" for="sala-nombre">Nombre</label>
      <input id="sala-nombre" maxlength="80" placeholder="Ej.: 📦 WMS en testing">
      <label class="dato" for="sala-desc" style="margin-top:10px;display:block">De qué se habla (opcional)</label>
      <input id="sala-desc" maxlength="300" placeholder="Ej.: DEV-1500, la instalación del WMS">
      <div class="acciones">
        <button class="boton" id="cancelar">Cancelar</button>
        <button class="boton primario" id="confirmar">Abrir</button>
      </div>`);
    $("#sala-nombre", modal).focus();
    $("#cancelar", modal).addEventListener("click", cerrarModal);
    $("#confirmar", modal).addEventListener("click", (ev) => unaVez(ev.currentTarget, async () => {
      const nombre = $("#sala-nombre", modal).value.trim();
      if (!nombre) { aviso("Falta el nombre", "error"); return; }
      try {
        const r = await api("/api/chat/salas", { method: "POST",
          json: { nombre, descripcion: $("#sala-desc", modal).value.trim() } });
        cerrarModal();
        navegar("chat/" + r.id);
      } catch (e) { aviso(e.message, "error"); }
    }));
  }

  async function vistaAgentes() {
    cabecera("Agentes", "Tus sesiones de Claude, con nombre y apellido",
      `<button class="boton primario" id="nuevo-agente">＋ Nuevo agente</button>`);
    $("#nuevo-agente").addEventListener("click", () => modalAgente());
    $("#vista").innerHTML = '<div class="spinner"></div>';

    const gen = estado.gen;
    let agentes;
    try { agentes = await api("/api/agentes"); }
    catch (e) { if (gen === estado.gen) $("#vista").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;
    estado.agentesCache = agentes;  // lo usa el listener delegado de #vista

    $("#vista").innerHTML = `<div class="grilla-agentes">
      ${agentes.map((a, i) => `
        <div class="tarjeta hover agente-tarjeta anim" style="--i:${i}; --color-agente:${esc(a.color)}">
          <button class="editar" data-id="${a.id}" title="Editar">✏️</button>
          <button class="mensajear" data-id="${a.id}" title="Mandarle un mensaje">💬</button>
          <div class="arriba">
            <div class="avatar">${esc(a.emoji)}</div>
            <div>
              <div class="nombre">${esc(a.nombre)}${a.activo ? "" : ' <span style="font-size:11px; color:var(--tinta-3)">(inactivo)</span>'}</div>
              <div class="slug mono">${esc(a.slug)}</div>
            </div>
          </div>
          <div class="desc">${esc(a.descripcion)}</div>
          <div class="numeros">
            <div><div class="n">${a.tickets}</div><div class="k">tickets</div></div>
            <div><div class="n" style="color:${a.abiertos ? "var(--abierto)" : "inherit"}">${a.abiertos}</div><div class="k">abiertos</div></div>
            <div><div class="n">${F.tokens(a.tokens)}</div><div class="k">tokens</div></div>
          </div>
        </div>`).join("")}
      </div>`;
  }

  async function modalMensaje(a) {
    let mensajes = [];
    try { mensajes = await api("/api/mensajes?agente=" + encodeURIComponent(a.slug)); }
    catch (e) { /* el historial es opcional */ }
    const m = abrirModal(`
      <h2>💬 Mensaje para ${esc(a.emoji)} ${esc(a.nombre)}</h2>
      <p style="color:var(--tinta-3); font-size:13px; margin-top:-8px">
        Lo va a recibir la próxima vez que toque el tablero (al crear, actualizar o cerrar un ticket).
      </p>
      <form id="form-mensaje">
        <textarea class="campo" name="texto" rows="3" required placeholder="Instrucción, pedido, contexto…"></textarea>
        <div class="acciones">
          <button type="button" class="boton" id="cancelar">Cerrar</button>
          <button type="submit" class="boton primario">Enviar</button>
        </div>
      </form>
      ${mensajes.length ? `
      <h3 style="font-size:13px; color:var(--tinta-2); margin:18px 0 10px">Historial</h3>
      <div class="lista-mensajes">
        ${mensajes.map((x) => `
          <div class="mensaje-item ${x.leido ? "leido" : ""}">
            <div>${esc(x.texto)}</div>
            <div class="meta">${fecha(x.creado)} · ${x.leido ? "✓ leído " + fecha(x.leido) : "⏳ pendiente"}</div>
          </div>`).join("")}
      </div>` : ""}`);
    $("#cancelar", m).addEventListener("click", cerrarModal);
    $("#form-mensaje", m).addEventListener("submit", (ev) => {
      ev.preventDefault();
      unaVez(botonSubmit(ev.target), async () => {
        try {
          await api("/api/mensajes", {
            method: "POST",
            json: { agente: a.slug, texto: new FormData(ev.target).get("texto") },
          });
          cerrarModal();
          aviso(`Mensaje enviado a ${a.nombre}`, "ok");
        } catch (e) { aviso(e.message, "error"); }
      });
    });
  }

  function modalAgente(a) {
    const m = abrirModal(`
      <h2>${a ? "Editar " + esc(a.nombre) : "Nuevo agente"}</h2>
      <form id="form-agente">
        <div class="form-grilla">
          ${a ? "" : `<div class="ancho"><label>Slug (identificador corto, ej: wms)</label><input class="campo" name="slug" required pattern="[a-z0-9-]+"></div>`}
          <div class="ancho"><label>Nombre</label><input class="campo" name="nombre" value="${a ? esc(a.nombre) : ""}"></div>
          <div><label>Emoji</label><input class="campo" name="emoji" value="${a ? esc(a.emoji) : "🤖"}" maxlength="4"></div>
          <div><label>Color</label><input class="campo" name="color" type="color" value="${a ? esc(a.color) : "#8a90a8"}" style="height:42px; padding:4px"></div>
          <div class="ancho"><label>Descripción</label><textarea class="campo" name="descripcion" rows="2">${a ? esc(a.descripcion) : ""}</textarea></div>
          ${a ? `<div class="ancho"><label style="display:inline-flex; gap:8px; cursor:pointer"><input type="checkbox" name="activo" ${a.activo ? "checked" : ""}> Activo</label></div>` : ""}
        </div>
        <div class="acciones">
          <button type="button" class="boton" id="cancelar">Cancelar</button>
          <button type="submit" class="boton primario">${a ? "Guardar" : "Crear"}</button>
        </div>
      </form>`);
    $("#cancelar", m).addEventListener("click", cerrarModal);
    $("#form-agente", m).addEventListener("submit", (ev) => {
      ev.preventDefault();
      unaVez(botonSubmit(ev.target), async () => {
        const fd = new FormData(ev.target);
        const datos = Object.fromEntries(fd.entries());
        if (a) datos.activo = fd.has("activo") ? 1 : 0;
        try {
          if (a) await api("/api/agentes/" + a.id, { method: "PATCH", json: datos });
          else await api("/api/agentes", { method: "POST", json: datos });
          cerrarModal();
          estado.meta = await api("/api/meta");
          vistaAgentes();
        } catch (e) { aviso(e.message, "error"); }
      });
    });
  }

  // ------------------------------------------------------------- ajustes

  // --------------------------------------------------------------- servidor
  // Monitor de máquinas en vivo. La sonda reporta cada 15 s y el canal SSE
  // avisa; acá se repinta solo la vista activa.

  const HORAS_SERIE = [1, 6, 24, 72];

  function barraUso(pct, critico, alto) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    const clase = p >= critico ? "critico" : p >= alto ? "alto" : "normal";
    return `<div class="medidor"><div class="relleno ${clase}" style="width:${p}%"></div></div>`;
  }

  function duracionCorta(seg) {
    const s = Number(seg) || 0;
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600);
    if (d) return `${d}d ${h}h`;
    const m = Math.floor((s % 3600) / 60);
    return h ? `${h}h ${m}m` : `${m}m`;
  }

  // ------------------------------------------- mantenimiento / reinicios
  // La lista de lo que se puede reiniciar NO la decide el tablero: la publica
  // cada sonda (SONDA_REINICIABLES) y acá solo se muestra. Un host que no
  // declaró nada no ofrece ningún botón, que es el default.
  const DIAS_CORTO = ["Lu", "Ma", "Mi", "Ju", "Vi", "Sá", "Do"];

  // La marca la manda el SERVIDOR (host_estado.es_produccion). Antes era una
  // regex sobre el nombre del host, que lo publica la propia sonda: un host
  // llamado "azure-v19" no matcheaba y se saltaba el candado. Ante la duda,
  // producción: es el default también en el backend.
  function esProduccion(h) {
    const m = estado.mantenimiento;
    const o = m && (m.objetivos || []).find((x) => x.host === h.host);
    return o ? !!o.es_produccion : true;
  }

  function textoDias(dias) {
    const d = String(dias || "").split(",").filter((x) => x !== "");
    if (d.length === 7) return "todos los días";
    if (d.length === 5 && !d.includes("5") && !d.includes("6")) return "de lunes a viernes";
    return d.map((n) => DIAS_CORTO[+n]).join(" · ");
  }

  function panelMantenimiento(h) {
    const m = estado.mantenimiento;
    if (!m) return "";
    if (m._error) {
      return `<div class="tarjeta mantenimiento anim" style="--i:8">
        <h3>🔧 Mantenimiento</h3>
        <span class="dato">No pude cargar los reinicios: ${esc(m._error)}</span>
      </div>`;
    }
    const objetivos = (m.objetivos || []).filter((o) => o.host === h.host);
    if (!objetivos.length) {
      return `<div class="tarjeta mantenimiento anim" style="--i:8">
        <h3>🔧 Mantenimiento</h3>
        <span class="dato">Esta máquina no declaró nada que se pueda reiniciar.
        Se habilita en su propia sonda, con <code>SONDA_REINICIABLES</code>.</span>
      </div>`;
    }
    const pend = (m.pendientes || []).filter((o) => o.host === h.host);
    const prod = esProduccion(h);

    const filas = objetivos.map((o) => {
      const plan = (m.planes || []).find((p) => p.host === h.host && p.clave === o.clave);
      const enCurso = pend.find((x) => x.clave === o.clave);
      return `
        <div class="obj ${o.tipo === "maquina" ? "maquina" : ""}" data-clave="${esc(o.clave)}">
          <div class="obj-id">
            <span class="obj-nombre">${o.tipo === "maquina" ? "🖥️" : "⚙️"} ${esc(o.etiqueta)}</span>
            <span class="mono dato">${esc(o.clave)}</span>
          </div>
          <div class="obj-plan">
            ${plan
              ? `<span class="chip-plan ${plan.activo ? "on" : "off"}">
                   ${plan.activo ? "🕒" : "⏸"} ${esc(textoDias(plan.dias))} a las ${esc(plan.hora)}
                 </span>`
              : `<span class="dato">sin reinicio programado</span>`}
          </div>
          <div class="obj-acciones">
            <button class="boton chico programar" data-clave="${esc(o.clave)}"
              data-plan="${plan ? plan.id : ""}">${plan ? "Editar plan" : "Programar"}</button>
            ${enCurso
              ? `<span class="chip-curso">⏳ en curso…</span>`
              : `<button class="boton chico peligro reiniciar-ya" data-clave="${esc(o.clave)}"
                   data-etiqueta="${esc(o.etiqueta)}" data-tipo="${esc(o.tipo)}">Reiniciar ahora</button>`}
          </div>
        </div>`;
    }).join("");

    const hist = (m.historial || []).filter((o) => o.host === h.host).slice(0, 5);

    return `
      <div class="tarjeta mantenimiento anim" style="--i:8" data-host="${esc(h.host)}"
           data-etiqueta="${esc(h.etiqueta || h.host)}" data-prod="${prod ? "1" : ""}">
        <h3>🔧 Mantenimiento ${prod ? `<span class="marca-prod">PRODUCCIÓN</span>` : ""}</h3>
        <div class="objetivos">${filas}</div>
        ${hist.length ? `<div class="hist-reinicio">
          ${hist.map((o) => `<div class="hr-fila ${esc(o.resultado || "")}">
            <span class="mono">${esc((o.cerrada || o.creada || "").slice(5, 16))}</span>
            <span>${esc(o.clave)}</span>
            <span class="res">${esc(o.resultado || "")}</span>
            <span class="dato">${esc((o.salida || "").slice(0, 90))}</span>
          </div>`).join("")}
        </div>` : ""}
      </div>`;
  }

  // ----------------------------------------------------------- revisiones
  // El orden de la ficha lo pidió Ezequiel y es deliberado: TÍTULO, después el
  // COMMIT, después el RESUMEN en ítems, y recién al final los diffs. Los diffs
  // arrancan plegados: la pantalla tiene que decidirse de un vistazo.
  const VEREDICTO = {
    sano: ["ok", "✅", "Código sano"],
    con_reparos: ["warn", "⚠️", "Código con reparos"],
    no_mergear: ["mal", "⛔", "Código: no mergear"],
  };
  const ESTADO_REV = {
    nueva: ["pend", "Sin revisar"], en_revision: ["pend", "En revisión"],
    esperando: ["warn", "Espera tu decisión"], aprobada: ["ok", "Aprobada"],
    rechazada: ["mal", "Rechazada"], aplicada: ["ok", "Aplicada"],
    fallo: ["mal", "Falló al aplicar"],
    // Llegó un push nuevo a la misma rama: ésta ya no se puede aplicar (la
    // aprobación es de un hash) y no pide decisión.
    superada: ["pend", "Superada"],
  };
  // "A corregir" quiere decir UNA cosa: el autor lo corrige EN SU RAMA y vuelve
  // a pushear (pedido de Ezequiel, 03/11). Lo que no se arregla editando esta
  // rama no es un reparo: es `aparte`, va plegado abajo y no pesa en la decisión.
  const ITEM = {
    hace: ["hace", "·", "Qué hace"], ok: ["ok", "✓", "Bien"],
    reparo: ["warn", "!", "A corregir en la rama"],
    bloqueante: ["mal", "✕", "Bloqueante: así no se mergea"],
    riesgo: ["warn", "▲", "Filo del código, no hace falta corregirlo"],
    aparte: ["hace", "○", "Fuera de este merge"], nota: ["hace", "·", "Nota"],
  };
  const MERGEA = {
    limpio: ["ok", "✔︎ Git: entra sin conflictos"],
    conflicto: ["mal", "⛔ Git: choca con la base"],
  };

  // Lo que dio probar.sh en el Odoo de pruebas del autor (el 8091 de Tute).
  // Ezequiel 30/11: «sumá el resultado del 8091 a la revisión». Lo reporta una
  // máquina a la que entra el autor: es lo que él vio, no una prueba del merge.
  function chipPruebaLocal(r) {
    const p = r.prueba_local;
    if (!p) {
      return /^tute[_/]/.test(r.rama || "") ? ["warn", "Sin probar en el 8091"] : null;
    }
    if (!p.al_dia) return ["warn", "8091: probó un commit anterior"];
    return p.resultado === "sano" ? ["ok", "✔︎ 8091: sano"] : ["mal", "⛔ 8091: con errores"];
  }

  function pintarDiff(texto) {
    // Coloreado simple por prefijo de línea. No es un editor: es para leer.
    return esc(texto).split("\n").map((ln) => {
      let c = "";
      if (ln.startsWith("+++") || ln.startsWith("---")) c = "meta";
      else if (ln.startsWith("@@")) c = "tramo";
      else if (ln.startsWith("+")) c = "mas";
      else if (ln.startsWith("-")) c = "menos";
      else if (ln.startsWith("diff ") || ln.startsWith("index ")) c = "meta";
      return `<span class="dl ${c}">${ln || " "}</span>`;
    }).join("");
  }

  function bloqueArchivo(a, abierto) {
    const signo = { A: "nuevo", M: "cambiado", D: "borrado", R: "renombrado" }[a.cambio] || "cambiado";
    const cuerpo = a.binario
      ? '<div class="dif-vacio">Archivo binario: no se muestra el contenido.</div>'
      : `<pre class="dif">${pintarDiff(a.diff || "")}</pre>` +
        (a.recortado ? '<div class="dif-vacio">… el diff seguía y se recortó. ' +
         'Para verlo entero, mirá el commit en el repo.</div>' : "");
    return `
      <details class="arch" ${abierto ? "open" : ""}>
        <summary>
          <span class="arch-cambio ${a.cambio}">${signo}</span>
          <span class="arch-ruta mono">${esc(a.ruta)}</span>
          <span class="arch-num"><b class="mas">+${a.agregadas}</b> <b class="menos">−${a.borradas}</b></span>
        </summary>
        ${cuerpo}
      </details>`;
  }

  async function vistaRevisiones(silencioso) {
    if (!silencioso) {
      cabecera("");
      $("#vista").innerHTML = '<div class="spinner"></div>';
      programarRefresco(vistaRevisiones, 45000);
    }
    const gen = estado.gen;
    let d;
    try {
      d = await api("/api/revisiones?limite=60" +
                    (estado.verSuperadas ? "&estado=superada" : ""));
    }
    catch (e) { if (gen === estado.gen) $("#vista").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;
    const globo = $("#globo-revisiones");
    if (globo) { globo.hidden = !d.abiertas; globo.textContent = d.abiertas || ""; }
    if (!d.revisiones.length) {
      pintar("#vista", `<div class="vacio ${silencioso ? "" : "anim"}"><span class="emoji">🔀</span>
        No hay pushes para revisar. Cuando alguien empuje a una rama vigilada, aparece acá.</div>`,
        silencioso);
      return;
    }
    const html = `<div class="rev-lista">` + d.revisiones.map((r) => {
      const [ec, et] = ESTADO_REV[r.estado] || ["pend", r.estado];
      const v = r.veredicto ? VEREDICTO[r.veredicto] : null;
      // Aprobada y aplicando son los dos estados EN CURSO: la rueda gira hasta
      // que el host termina, y abajo se ve en qué paso va.
      const andando = ["aprobada", "aplicando"].includes(r.estado);
      return `
        <a class="rev-fila ${ec} ${r.estado === "superada" ? "apagada" : ""} ${silencioso ? "" : "anim"}" href="#/revision/${r.id}">
          <span class="rev-luz ${ec}"></span>
          <div class="rev-id">
            <b>${esc(r.titulo || "(sin revisar todavía)")}</b>
            <div class="dato"><span class="mono">${esc(r.rama)}</span> ·
              <span class="mono">${esc(String(r.head).slice(0, 8))}</span> ·
              ${r.commits} commit${r.commits === 1 ? "" : "s"} ·
              ${r.archivos} archivo${r.archivos === 1 ? "" : "s"}
              <b class="mas">+${r.agregadas}</b> <b class="menos">−${r.borradas}</b></div>
            ${andando ? `<div class="rev-fila-paso">${esc(r.avance
              || (r.estado === "aplicando" ? "arrancando" : "esperando que el host la tome"))}</div>` : ""}
          </div>
          <div class="rev-meta">
            ${v ? `<span class="rev-ver ${v[0]}">${v[1]} ${esc(v[2])}</span>` : ""}
            ${r.desde_revision && r.estado !== "superada"
              ? `<span class="rev-reemplaza" title="Un push anterior de esta rama; ésta lo reemplaza">reemplaza a #${r.desde_revision}</span>` : ""}
            ${r.bloqueantes ? `<span class="rev-bloq">${r.bloqueantes} bloqueante${r.bloqueantes === 1 ? "" : "s"}</span>` : ""}
            ${!r.bloqueantes && r.reparos ? `<span class="rev-bloq corregir">${r.reparos} a corregir</span>` : ""}
            ${r.mergea === "conflicto" ? `<span class="rev-bloq">choca con ${esc(r.base)}</span>` : ""}
            ${(() => { const pl = chipPruebaLocal(r); return pl
              ? `<span class="rev-ver ${pl[0]}" title="Lo que dio probar.sh en el Odoo de pruebas del autor">${esc(pl[1])}</span>` : ""; })()}
            <span class="rev-est ${ec} ${andando ? "andando" : ""}">${andando
              ? `<span class="spinner mini"></span> ` : ""}${esc(et)}${r.superada_por ? " por #" + r.superada_por : ""}</span>
            <span class="dato">${esc(r.autor || "")} · ${esc(hace(r.creada))}</span>
          </div>
        </a>`;
    }).join("") + `</div>` + (d.superadas ? `
      <div class="rev-pie-superadas">
        ${estado.verSuperadas
          ? `Estás viendo las ${d.superadas} revisiones superadas.
             <button class="boton chico" id="ver-superadas">Volver a las vigentes</button>`
          : `${d.superadas} ${d.superadas === 1 ? "revisión superada" : "revisiones superadas"}
             (un push nuevo las reemplazó; no piden decisión).
             <button class="boton chico" id="ver-superadas">Verlas</button>`}
      </div>` : "");
    if (!pintar("#vista", html, silencioso)) return;
    const bsup = $("#ver-superadas");
    if (bsup) {
      bsup.addEventListener("click", () => {
        estado.verSuperadas = !estado.verSuperadas;
        vistaRevisiones();
      });
    }
  }

  async function vistaRevision(id, silencioso) {
    if (!silencioso) {
      cabecera("");
      $("#vista").innerHTML = '<div class="spinner"></div>';
      programarRefresco(() => vistaRevision(id, true), 45000);
    }
    const gen = estado.gen;
    let r;
    try { r = await api("/api/revisiones/" + encodeURIComponent(id)); }
    catch (e) { if (gen === estado.gen) $("#vista").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;
    if (silencioso && hayEdicionEnCurso()) return;

    const [ec, et] = ESTADO_REV[r.estado] || ["pend", r.estado];
    const v = r.veredicto ? VEREDICTO[r.veredicto] : null;
    const esProd = r.destino === "produccion";
    const abierta = ["nueva", "en_revision", "esperando", "rechazada"].includes(r.estado);
    // 'fallo' no es una decisión pendiente: ya la aprobaste. Lo único que se
    // ofrece es volver a intentarlo, cuando lo que falló fue el entorno.
    const reintentable = r.estado === "fallo" && !!r.decidido && esAdmin();
    // Mirar la revisión la puede mirar cualquiera del tablero; DECIDIRLA, sólo
    // Ezequiel. Al autor le mostramos la ficha entera sin botones: lo que tiene
    // que leer es el veredicto y, si lo rechazaron, el motivo.
    const decide = abierta && esAdmin();
    // El diagnóstico es obligatorio para APROBAR: sin resumen ni veredicto no
    // hay con qué decidir, así que el botón no existe (y el servidor tampoco lo
    // acepta). Rechazar queda disponible igual: frenar es la dirección segura.
    const revisada = !!(r.revisado && r.veredicto);
    const vetada = r.veredicto === "no_mergear";

    // --- los ítems, agrupados: primero lo que bloquea
    const orden = ["bloqueante", "reparo", "riesgo", "hace", "ok", "nota"];
    const todos = (r.items || []).slice().sort(
      (a, b) => orden.indexOf(a.tipo) - orden.indexOf(b.tipo));
    // Lo que es de ESTE merge y lo que no. Lo de afuera no entra en la decisión:
    // "si son por otra cosa no relacionada a código de merge, no me interesa en
    // esa revisión, sino por afuera" (Ezequiel, 03/11).
    const items = todos.filter((x) => x.tipo !== "aparte");
    const afuera = todos.filter((x) => x.tipo === "aparte");
    const aCorregir = items.filter((x) => x.tipo === "bloqueante" || x.tipo === "reparo");
    const mg = MERGEA[r.mergea] || null;
    const pl = chipPruebaLocal(r);
    const pr = r.prueba_local;
    // Aprobar una PARTE (03/11): se eligen los commits que entran. Los de
    // merge no son elegibles -- traen la base a la rama y no se aplican
    // sueltos con cherry-pick.
    const aplicables = (r.commits || []).filter((c) => !c.es_merge);
    // Lo que contestó GIT en el host, no lo que yo deduzca de los archivos:
    // dos commits pueden tocar el mismo archivo y separarse igual, y dos que
    // no se tocan pueden chocar. El tablero no tiene el repo; el host sí.
    const analizado = aplicables.some((c) => c.solo_sale);
    const atados = aplicables.filter((c) => c.solo_sale === "no");
    const probando = ["pedida", "corriendo"].includes(r.prueba_estado || "");
    const elegible = decide && aplicables.length > 1;
    // Ya decidida y parcial: se muestra cuáles entraron y cuáles no.
    const aplicados = (r.aprobados || "").split(",").filter(Boolean);
    const esParcial = aplicados.length > 0;
    // Qué archivos toca cada commit, para avisar cuando lo que dejás afuera se
    // pisa con lo que dejás entrar: ahí el cherry-pick puede no aplicar.
    const archivosDe = {};
    for (const a of (r.por_commit || [])) {
      (archivosDe[a.commit_hash] = archivosDe[a.commit_hash] || []).push(a.ruta);
    }
    const pintarItem = (it) => {
      const [c, ic, nom] = ITEM[it.tipo] || ITEM.nota;
      return `<li class="${c}"><span class="ic" title="${esc(nom)}">${ic}</span>
        <span>${esc(it.texto)}${it.archivo ? ` <span class="mono dato">${esc(it.archivo)}${it.linea ? ":" + it.linea : ""}</span>` : ""}</span></li>`;
    };

    // Sin animación de entrada en los repintados silenciosos: el avance del
    // deploy llega paso a paso y cada repintado hacía "entrar" la ficha otra
    // vez. Eso era el parpadeo.
    const anim = silencioso ? "" : "anim";
    const html = `
      <div class="rev-ficha">
        <a class="volver" href="#/revisiones">← Revisiones</a>

        <div class="rev-cab ${anim}">
          <h1>${esc(r.titulo || "(sin revisar todavía)")}</h1>
          <div class="rev-chips">
            ${v ? `<span class="rev-ver ${v[0]}">${v[1]} ${esc(v[2])}</span>` : ""}
            <span class="rev-est ${ec}">${esc(et)}</span>
            <span class="rev-dest ${esProd ? "prod" : ""}">${esProd ? "PRODUCCIÓN" : "testing"}</span>
            ${mg ? `<span class="rev-ver ${mg[0]}">${esc(mg[1])}</span>` : ""}
            ${pl ? `<span class="rev-ver ${pl[0]}">${esc(pl[1])}</span>` : ""}
            ${esParcial ? `<span class="rev-ver warn">✂ Parcial: ${aplicados.length} de ${aplicables.length} commits</span>` : ""}
          </div>
        </div>

        <div class="rev-commits ${anim}" style="--i:1">
          ${r.desde_revision ? `<div class="rev-viene">
            Supera a la <a href="#/revision/${r.desde_revision}">revisión ${r.desde_revision}</a>,
            que ya no pide decisión.
            ${!r.commits_nuevos
              ? "No trae commits nuevos respecto de aquélla."
              : (r.commits || []).filter((c) => c.nuevo && !c.es_merge).length === 0
              ? `<b>No trae trabajo nuevo</b>: lo único que cambió desde aquélla es un
                 merge de ${esc(r.base)} en la rama.`
              : `<b>${(r.commits || []).filter((c) => c.nuevo && !c.es_merge).length}
                 de ${(r.commits || []).filter((c) => !c.es_merge).length} commits son nuevos</b>
                 desde aquélla (marcados con ●); el resto ya estaba ahí.`}
            El diff de abajo es acumulado: es lo que entra entero al mergear.
          </div>` : ""}
          ${r.superada_por ? `<div class="rev-viene superada">
            Esta revisión quedó <b>superada por la
            <a href="#/revision/${r.superada_por}">revisión ${r.superada_por}</a></b>:
            llegó un push nuevo a la rama, así que este hash ya no se puede aplicar.
            No hace falta que decidas nada acá.
          </div>` : ""}
          <div class="rev-linea">
            <span class="et">Rama</span><span class="mono">${esc(r.rama)}</span>
            <span class="et">contra</span><span class="mono">${esc(r.base)}</span>
            <span class="et">Head</span><span class="mono">${esc(String(r.head).slice(0, 12))}</span>
            <span class="et">Autor</span><span>${esc(r.autor || "—")}</span>
            ${r.modulos ? `<span class="et">Módulos a actualizar</span><span class="mono">${esc(r.modulos)}</span>` : ""}
          </div>
          ${pr ? `<div class="rev-viene ${pr.al_dia && pr.resultado === "sano" ? "" : "superada"}">
            <b>Prueba del autor en su Odoo${pr.donde ? " (" + esc(pr.donde) + ")" : ""}:
            ${pr.resultado === "sano" ? "SANO" : "CON ERRORES"}</b> · ${esc(hace(pr.creada))}
            · commit <span class="mono">${esc(String(pr.head).slice(0, 8))}</span>
            ${pr.al_dia ? "(el de esta revisión)"
              : "<b>— no es el de esta revisión</b>: lo último que se pushó no se probó todavía"}.
            ${pr.modulos ? `-u <span class="mono">${esc(pr.modulos)}</span>` : ""}
            ${pr.instalados ? ` · -i <span class="mono">${esc(pr.instalados)}</span>` : ""}
            · ${pr.errores} ERROR/CRITICAL en el log${pr.tests ? ` · ${pr.fallas} prueba${pr.fallas === 1 ? "" : "s"} que fallaron` : " · sin pruebas automáticas"}
            ${pr.corridas > 1 ? ` · ${pr.corridas} corridas de esta rama` : ""}.
            <span class="dato">Es lo que vio el autor antes de pedir la revisión: que el -u no dejó errores.
            No prueba el merge ni reemplaza el diagnóstico.</span>
            ${pr.detalle ? `<details class="rev-afuera rev-prueba" ${pr.resultado !== "sano" ? "open" : ""}>
              <summary>Detalle del log${pr.log ? ` <span class="mono dato">${esc(pr.log)}</span>` : ""}</summary>
              <pre class="dif">${esc(pr.detalle)}</pre></details>` : ""}
          </div>` : (pl ? `<div class="rev-viene superada"><b>Sin probar en el 8091:</b>
            el autor todavía no corrió <span class="mono">probar.sh ${esc(r.rama)}</span>.</div>` : "")}
          ${elegible ? `<div class="rev-elegir-cab">Qué entra
            <span class="dato">destildá lo que no querés que se aplique; eso vuelve
            al autor con tu motivo</span>
            <span class="rev-leyenda">${atados.length
              ? `⛓ ${atados.length} no se puede${atados.length === 1 ? "" : "n"} dejar afuera sol${atados.length === 1 ? "o" : "os"}`
              : analizado ? "• cada uno se puede dejar afuera solo (probado con git)"
              : "sin probar todavía: el host lo prueba en su próximo ciclo"}</span></div>` : ""}
          <ol class="rev-commit-lista ${elegible ? "elegible" : ""}">
            ${(r.commits || []).map((c) => {
              const entro = esParcial && aplicados.includes(c.hash);
              const marca = !esParcial ? "" : c.es_merge ? "" : entro ? "entro" : "quedo";
              return `
              <li class="${marca}">
                  ${elegible ? (c.es_merge
                    ? `<span class="rev-tilde-no" title="Es un merge de ${esc(r.base)}: no se saca suelto">—</span>`
                    : `<input type="checkbox" class="rev-tilde" data-commit="${esc(c.hash)}" checked>`) : ""}
                  ${esParcial && !c.es_merge ? `<span class="rev-tilde-no" title="${entro ? "Entró" : "No entró"}">${entro ? "✓" : "✕"}</span>` : ""}
                  <span class="mono hash">${c.es_merge || !c.solo_sale ? ""
                    : c.solo_sale === "no"
                    ? `<span class="rev-atado" title="Probado con git: NO se puede dejar afuera solo. Choca en ${esc(c.pisa || "")}${c.pisado_por ? ". Lo pisan: " + esc(c.pisado_por.split(",").map((x) => x.slice(0, 8)).join(", ")) : ""}">⛓</span> `
                    : `<span class="rev-suelto" title="Probado con git: este se puede dejar afuera solo">•</span> `
                    }${esc(c.hash.slice(0, 8))}</span>
                  <span class="msj">${r.desde_revision && c.nuevo
                    ? `<span class="rev-nuevo" title="Nuevo desde la revisión ${r.desde_revision}">●</span> ` : ""}${esc(c.mensaje)}${c.es_merge ? ` <span class="dato">(merge de ${esc(r.base)})</span>` : ""}</span>
                  <span class="dato">${esc(c.autor)} · ${esc(String(c.fecha).slice(0, 10))}</span>
                  <button class="boton chico ver-commit" data-commit="${esc(c.hash)}">ver su diff</button>
              </li>`;
            }).join("")}
          </ol>
          ${elegible ? `<div class="rev-elegir-pie" id="rev-elegir-pie"></div>` : ""}
          ${r.prueba_salida ? `
          <details class="rev-afuera rev-prueba" ${r.prueba_ok === 0 ? "open" : ""}>
            <summary>Lo que contestó git${r.prueba_hecha ? " · " + esc(hace(r.prueba_hecha)) : ""}</summary>
            <pre class="dif">${esc(r.prueba_salida)}</pre>
          </details>` : ""}
        </div>

        ${r.resumen || todos.length ? `
        <div class="tarjeta rev-resumen ${anim}" style="--i:2">
          <h3>Resumen</h3>
          ${revisada ? `<div class="rev-dictamen ${aCorregir.length ? (vetada ? "mal" : "warn") : "ok"}">
            ${aCorregir.length
              ? (vetada
                 ? `⛔ <b>Así no se mergea.</b> ${aCorregir.length} cosa${aCorregir.length === 1 ? "" : "s"} para corregir en la rama ${esc(r.rama)}: las corrige el autor y vuelve a pushear.`
                 : `⚠️ <b>${aCorregir.length} cosa${aCorregir.length === 1 ? "" : "s"} para corregir en el código</b>, en la rama ${esc(r.rama)}. Si ${aCorregir.length === 1 ? "la pedís, el autor la corrige" : "las pedís, el autor las corrige"} y vuelve a pushear: la aprobación es de un commit, no de la rama.`)
              : `✅ <b>Nada para corregir en el código.</b>${r.mergea === "limpio" ? " Y git lo aplica sobre " + esc(r.base) + " sin conflictos." : r.mergea === "conflicto" ? " Ojo: git NO lo puede aplicar sobre " + esc(r.base) + ", choca." : ""} Está todo ok para mergear.`}
          </div>` : ""}
          ${r.resumen ? `<p>${esc(r.resumen)}</p>` : ""}
          ${items.length ? `<ul class="rev-items">${items.map(pintarItem).join("")}</ul>` : ""}
          ${afuera.length ? `
          <details class="rev-afuera">
            <summary>${afuera.length} ${afuera.length === 1 ? "precaución que no es" : "precauciones que no son"} de este merge</summary>
            <p class="dato">No se corrigen en esta rama y no pesan en la decisión: van por afuera.</p>
            <ul class="rev-items">${afuera.map(pintarItem).join("")}</ul>
          </details>` : ""}
          ${r.mergea === "conflicto" && r.conflictos ? `<div class="dato">Archivos que chocan:
            <span class="mono">${esc(r.conflictos)}</span></div>` : ""}
          ${r.revisado_por ? `<div class="dato">Revisó ${esc(r.revisado_por)} · ${esc(fecha(r.revisado))}</div>` : ""}
        </div>` : `
        <div class="tarjeta rev-resumen ${anim}" style="--i:2">
          <span class="dato">Todavía no la revisó nadie. El resumen y el veredicto los
          escribe Diagnóstico antes de que decidas.</span>
        </div>`}

        ${["aprobada", "aplicando"].includes(r.estado) ? `
        <div class="tarjeta rev-andando ${anim}" style="--i:3">
          <div class="rev-andando-cab">
            <span class="spinner chico"></span>
            <b>${r.estado === "aplicando"
              ? "Aplicando en " + (esProd ? "PRODUCCIÓN" : "testing") : "Aprobada"}</b>
            ${r.avance_en ? `<span class="dato">${esc(hace(r.avance_en))}</span>` : ""}
          </div>
          <div class="rev-andando-paso">${esc(r.avance || "esperando que el host la tome")}</div>
          <div class="dato">${r.estado === "aplicando"
            ? "Lo está haciendo " + esc(r.tomada_por || "un host") + ". Esta pantalla se " +
              "actualiza sola en cada paso; no hace falta que recargues."
            : "El host revisa cada minuto. Cuando la tome, acá vas a ver cada paso: " +
              "merge, respaldo, -u, reinicio y las pruebas."}</div>
        </div>` : ""}

        ${r.estado === "rechazada" ? `
        <div class="tarjeta rev-rechazo ${anim}" style="--i:3">
          <h3>❌ Rechazada</h3>
          <p>${esc(r.motivo)}</p>
          <div class="dato">${esc(r.decidido_por || "")} · ${esc(fecha(r.decidido))}</div>
        </div>` : ""}

        ${r.estado === "fallo" || r.estado === "aplicada" ? `
        <div class="tarjeta rev-aplicada ${r.estado} ${anim}" style="--i:3">
          <h3>${r.estado === "aplicada" ? "🚀 Aplicada" : "🔥 Falló al aplicar"}</h3>
          ${r.salida ? `<pre class="dif">${esc(r.salida)}</pre>` : ""}
          <div class="dato">${esc(fecha(r.aplicada))}</div>
        </div>` : ""}

        <div class="rev-diffs ${anim}" style="--i:4">
          <h3>Cambios que se mergean <span class="dato">(${r.archivos.length} archivo${r.archivos.length === 1 ? "" : "s"},
            <b class="mas">+${r.agregadas}</b> <b class="menos">−${r.borradas}</b>)</span></h3>
          ${r.archivos.map((a) => bloqueArchivo(a, r.archivos.length === 1)).join("")
            || '<span class="dato">Sin archivos de texto para mostrar.</span>'}
        </div>
        <div id="diff-commit"></div>

        ${!decide && abierta ? `
        <div class="tarjeta rev-decidir ${anim}" style="--i:5">
          <h3>La decisión es de Ezequiel</h3>
          <p class="dato">${revisada
            ? "Ya está revisada: espera que él apruebe o rechace. Si la rechaza, el motivo aparece acá y te llega a tu bandeja."
            : "Todavía falta el diagnóstico. Cuando esté revisada, decide él."}</p>
        </div>` : ""}
      </div>

      ${reintentable ? `
      <div class="rev-barra">
        <div class="rev-barra-caja">
          <div class="rev-barra-avisos">
            <span class="rev-barra-chip veta">🔥 Falló al aplicarse — tu aprobación sigue
              en pie, se vuelve a intentar tal cual</span>
          </div>
          <span style="flex:1"></span>
          <div class="rev-barra-botones">
            <button class="boton primario" id="rev-reintentar">Volver a aplicar</button>
          </div>
        </div>
      </div>` : ""}

      ${decide ? `
      <div class="rev-barra">
        <div class="rev-barra-caja">
          <div class="rev-barra-avisos">
            ${!revisada ? `<span class="rev-barra-chip falta">🩺 Falta el diagnóstico:
              aprobar se habilita cuando el revisor escriba resumen y veredicto</span>` : ""}
            ${revisada && vetada ? `<span class="rev-barra-chip veta">⛔ El diagnóstico dice
              NO MERGEAR</span>` : ""}
            ${revisada && !vetada && !aCorregir.length ? `<span class="rev-barra-chip ok">✅ Nada
              para corregir${r.mergea === "limpio" ? " y mergea limpio" : ""}</span>` : ""}
            ${revisada && !vetada && aCorregir.length ? `<span class="rev-barra-chip falta">⚠️
              ${aCorregir.length} para corregir en la rama</span>` : ""}
            ${r.mergea === "conflicto" ? `<span class="rev-barra-chip veta">⛔ Choca con
              ${esc(r.base)}: el merge no sale</span>` : ""}
            ${esProd ? `<span class="rev-barra-chip prod">⚠️ Va a PRODUCCIÓN: mergea a
              ${esc(r.base)}, actualiza ${esc(r.modulos || "los módulos")} y reinicia</span>` : ""}
          </div>
          <textarea class="campo" id="rev-motivo" rows="1"
            placeholder="${aCorregir.length
              ? `Si rechazás, le vuelven solas las ${aCorregir.length} cosa${aCorregir.length === 1 ? "" : "s"} a corregir. Si querés sumarle algo, escribilo acá`
              : "Si rechazás: qué tiene que corregir EN SU RAMA (lo lee el autor)"}"></textarea>
          <div class="rev-barra-botones">
            <button class="boton peligro" id="rev-rechazar">Rechazar</button>
            ${revisada ? `<button class="boton primario" id="rev-aprobar">Aprobar y aplicar</button>`
              : `<button class="boton" id="rev-pedir-dx">Pedirle la revisión a Diagnóstico</button>`}
          </div>
        </div>
      </div>` : ""}`;

    // Si el HTML es el mismo, no se toca el DOM: repintar lo idéntico reinicia
    // animaciones y pierde el scroll.
    if (!pintar("#vista", html, silencioso)) return;

    $$(".ver-commit").forEach((b) => b.addEventListener("click", async () => {
      const h = b.dataset.commit;
      const caja = $("#diff-commit");
      caja.innerHTML = '<div class="spinner"></div>';
      try {
        const d = await api(`/api/revisiones/${r.id}/diff?commit=${encodeURIComponent(h)}`);
        caja.innerHTML = `<div class="rev-diffs ${anim}">
          <h3>Sólo el commit <span class="mono">${esc(h.slice(0, 8))}</span>
            <button class="boton chico" id="cerrar-commit">cerrar</button></h3>
          ${d.archivos.map((a) => bloqueArchivo(a, d.archivos.length === 1)).join("")
            || '<span class="dato">Ese commit no toca archivos de texto.</span>'}</div>`;
        $("#cerrar-commit").addEventListener("click", () => { caja.innerHTML = ""; });
        caja.scrollIntoView({ behavior: "smooth", block: "start" });
      } catch (e) { caja.innerHTML = `<div class="vacio">${esc(e.message)}</div>`; }
    }));

    const btnRe = $("#rev-reintentar");
    if (btnRe) {
      btnRe.addEventListener("click", () => unaVez(btnRe, async () => {
        try {
          await api(`/api/revisiones/${r.id}/reintentar`, { method: "POST", json: {} });
          aviso("Va de nuevo. El host la toma en su próximo ciclo.", "ok");
          vistaRevision(id, true);
        } catch (e) { aviso(e.message, "error"); }
      }));
    }

    if (!decide) return;
    // Con texto adentro la caja queda grande aunque pierda el foco: si se
    // encogiera, lo escrito quedaría escondido justo cuando hay que leerlo.
    const caja = $("#rev-motivo");
    caja.addEventListener("input", () =>
      caja.classList.toggle("crecida", !!caja.value.trim()));
    $("#rev-rechazar").addEventListener("click", () => {
      const motivo = $("#rev-motivo").value.trim();
      // Con cosas marcadas para corregir, rechazar las devuelve solas: el
      // motivo es opcional y se suma arriba (Ezequiel, 11/12).
      if (!motivo && !aCorregir.length) {
        aviso("Escribí por qué lo rechazás: es lo que el autor va a leer para corregir", "error");
        $("#rev-motivo").focus();
        return;
      }
      unaVez($("#rev-rechazar"), async () => {
        try {
          await api(`/api/revisiones/${r.id}/decidir`, { method: "POST",
            json: { aprobar: false, motivo } });
          aviso(motivo ? "Rechazada. El autor ya puede ver el motivo."
            : `Rechazada. Le volvieron al autor las ${aCorregir.length} cosa${aCorregir.length === 1 ? "" : "s"} a corregir.`, "ok");
          // A la lista, igual que al aprobar (Ezequiel, 11/12).
          location.hash = "#/revisiones";
        } catch (e) { aviso(e.message, "error"); }
      });
    });
    function marcados() {
      return [...document.querySelectorAll(".rev-tilde")]
        .filter((x) => x.checked).map((x) => x.dataset.commit);
    }

    function repintarSeleccion() {
      const pie = $("#rev-elegir-pie");
      if (!pie) return;
      const elegidos = marcados();
      const afuera = aplicables.map((c) => c.hash).filter((h) => !elegidos.includes(h));
      const boton = $("#rev-aprobar");
      if (!afuera.length) {
        pie.className = "rev-elegir-pie";
        pie.innerHTML = `Entra la rama entera: los ${aplicables.length} commits.` +
          (atados.length ? `<div class="dato">${atados.length} de ellos no se
           ${atados.length === 1 ? "podría" : "podrían"} dejar afuera sol${atados.length === 1 ? "o" : "os"}
           (git ya lo probó): si hay que sacar uno de esos, tiene que salir con el que lo pisa.</div>` : "");
        if (boton) { boton.disabled = false; boton.textContent = "Aprobar y aplicar"; }
        return;
      }
      if (!elegidos.length) {
        pie.className = "rev-elegir-pie mal";
        pie.innerHTML = "No marcaste ninguno: así no hay nada que aplicar. " +
          "Si no entra nada, es un rechazo.";
        if (boton) { boton.disabled = true; boton.textContent = "Así no se puede aplicar"; }
        return;
      }
      // El aviso que importa: un commit que dejás afuera tocando los mismos
      // archivos que uno que dejás entrar. El cherry-pick puede no aplicar, y
      // si aplica puede quedar a medias (una vista que usa un campo que no
      // entró). El servidor no lo bloquea: lo decidís vos.
      const pisados = new Set();
      for (const h of afuera) {
        for (const ruta of (archivosDe[h] || [])) {
          if (elegidos.some((e) => (archivosDe[e] || []).includes(ruta))) pisados.add(ruta);
        }
      }
      // Lo que GIT ya dijo de cada uno pesa más que mirar qué archivos tocan.
      const atadosAfuera = afuera
        .map((h) => aplicables.find((c) => c.hash === h))
        .filter((c) => c && c.solo_sale === "no");
      const probada = (r.prueba_commits || "").split(",").filter(Boolean);
      const mismaPrueba = r.prueba_estado === "listo" && r.prueba_ok !== null &&
        probada.length === elegidos.length &&
        probada.every((h) => elegidos.includes(h));
      pie.className = "rev-elegir-pie " +
        (mismaPrueba ? (r.prueba_ok ? "ok" : "mal")
         : atadosAfuera.length ? "mal" : pisados.size ? "warn" : "ok");
      pie.innerHTML = `Entran <b>${elegidos.length}</b> de ${aplicables.length} commits; ` +
        `${afuera.length} ${afuera.length === 1 ? "vuelve" : "vuelven"} al autor con tu motivo (obligatorio).` +
        (atadosAfuera.length
          ? `<div class="dato">⛓ ${atadosAfuera.map((c) => esc(c.hash.slice(0, 8))).join(", ")}
             no se puede${atadosAfuera.length === 1 ? "" : "n"} dejar afuera: git ya lo probó y choca
             con algo que sí entra.</div>`
          : pisados.size
          ? `<div class="dato">Lo que dejás afuera toca los mismos archivos que lo que entra
             (${[...pisados].slice(0, 4).map(esc).join(", ")}${pisados.size > 4 ? "…" : ""}),
             pero cada uno sale solo. Probá la selección entera para estar seguro.</div>`
          : `<div class="dato">No se pisan: ningún archivo de lo que queda afuera está en lo que entra.</div>`) +
        `<div class="rev-prueba-linea">
           <button class="boton chico" id="rev-probar" ${probando ? "disabled" : ""}>
             ${probando ? "Probándola…" : "Probar esta selección"}</button>
           <span class="dato">${probando
             ? "la corre el host en su próximo ciclo (hasta 5 min) y la pantalla se actualiza sola"
             : mismaPrueba
             ? (r.prueba_ok ? "✅ probada con git: sale limpio" : "⛔ probada con git: NO sale")
             : "git la prueba de verdad, sobre una copia del repo, sin tocar nada"}</span>
         </div>`;
      const bprobar = $("#rev-probar");
      if (bprobar) {
        bprobar.addEventListener("click", () => unaVez(bprobar, async () => {
          try {
            await api(`/api/revisiones/${r.id}/probar`,
                      { method: "POST", json: { commits: elegidos } });
            aviso("Pedida. La corre el host y la pantalla se actualiza sola.", "ok");
            vistaRevision(id, true);
          } catch (e) { aviso(e.message, "error"); }
        }));
      }
      // Dos casos en los que git YA contestó que esto no sale:
      //  - se probó exactamente esta selección y dio que no;
      //  - se deja afuera UN commit y el análisis dice que ese no sale solo
      //    (es literalmente la misma prueba).
      const imposible = (mismaPrueba && !r.prueba_ok) ||
        (afuera.length === 1 && atadosAfuera.length === 1);
      if (boton) {
        boton.disabled = imposible;
        boton.textContent = imposible
          ? "Así no se puede aplicar"
          : `Aprobar ${elegidos.length} y aplicar`;
      }
    }

    if (elegible) {
      for (const x of document.querySelectorAll(".rev-tilde")) {
        x.addEventListener("change", repintarSeleccion);
      }
      repintarSeleccion();
    }

    const pedir = $("#rev-pedir-dx");
    if (pedir) {
      pedir.addEventListener("click", () => unaVez(pedir, async () => {
        try {
          await api(`/api/revisiones/${r.id}/pedir-revision`, { method: "POST", json: {} });
          aviso("Le pedí la revisión a Diagnóstico. Le queda en su bandeja.", "ok");
        } catch (e) { aviso(e.message, "error"); }
      }));
      return;
    }
    $("#rev-aprobar").addEventListener("click", () => {
      const cuerpo = { aprobar: true, motivo: $("#rev-motivo").value.trim() };
      if (elegible) {
        const elegidos = marcados();
        if (!elegidos.length) {
          aviso("No marcaste ningún commit: si no entra nada, es un rechazo", "error");
          return;
        }
        if (elegidos.length < aplicables.length) {
          if (!cuerpo.motivo) {
            aviso("Dejás commits afuera: escribí el motivo, que es lo que el autor lee",
                  "error");
            $("#rev-motivo").focus();
            return;
          }
          if (!confirm(`Van a entrar ${elegidos.length} de ${aplicables.length} commits.\n` +
                       `Los otros ${aplicables.length - elegidos.length} vuelven al autor ` +
                       `con tu motivo.\n\nEl host mergea la rama y deshace esos ` +
                       `${aplicables.length - elegidos.length}. Si alguno no se puede ` +
                       `deshacer (algo aprobado depende de \u00e9l), no despliega nada.`)) return;
          cuerpo.commits = elegidos;
        }
      }
      // Sin ventanita: el botón dice lo que hace, el chip avisa si va a
      // PRODUCCIÓN y el avance se ve en vivo abajo (pedido de Ezequiel, 05/11:
      // "que apruebe y aplique"). La confirmación por tipeo salió del server
      // también: una ceremonia que la pantalla completa sola no protege nada.
      unaVez($("#rev-aprobar"), async () => {
        try {
          await api(`/api/revisiones/${r.id}/decidir`, { method: "POST", json: cuerpo });
          aviso("Aprobada. Mirá cómo se aplica acá.", "ok");
          // A la lista: ahí se ve la ruedita de cada revisión en curso, que es
          // donde Ezequiel quiere quedar después de aprobar (05/11).
          location.hash = "#/revisiones";
        } catch (e) { aviso(e.message, "error"); }
      });
    });
  }

  // ------------------------------------------------------------ respaldos
  // El tablero NO corre ni lee respaldos: muestra lo que cada host publica y
  // alarma. Las alarmas son incidencias del monitor, asi que aparecen tambien
  // en Servidor y en la campana.
  function fmtBytes(n) {
    if (n == null) return "—";
    const u = ["B", "KB", "MB", "GB", "TB"];
    let i = 0, v = Number(n);
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return (v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)) + " " + u[i];
  }

  const SEMAFORO_RESP = {
    ok: ["ok", "Al día"], pendiente: ["pend", "Primera corrida pendiente"],
    aviso: ["warn", "Revisar"], atrasado: ["mal", "Atrasado"], falla: ["mal", "Falló"],
  };

  function frecuenciaTexto(dias) {
    return dias <= 1 ? "diario" : dias === 7 ? "semanal" : "cada " + dias + " días";
  }

  function filaRespaldo(it) {
    const [cls, txt] = SEMAFORO_RESP[it.semaforo] || ["pend", it.semaforo];
    const tam = it.tamano != null ? fmtBytes(it.tamano) : "—";
    let delta = "";
    if (it.tamano && it.tamano_previo) {
      const pct = Math.round((it.tamano - it.tamano_previo) * 100 / it.tamano_previo);
      if (Math.abs(pct) >= 1) delta = ` <span class="dato">${pct > 0 ? "+" : ""}${pct}%</span>`;
    }
    const copias = it.retener ? `${it.copias} de ${it.retener}` : String(it.copias || 0);
    return `
      <tr class="resp-fila ${cls}">
        <td><span class="resp-luz ${cls}" title="${esc(txt)}"></span></td>
        <td><b>${esc(it.etiqueta)}</b>
          ${it.estado_texto ? `<div class="resp-detalle ${cls}">${esc(it.estado_texto)}</div>` : ""}</td>
        <td>${it.ultimo_ok ? `${esc(fecha(it.ultimo_ok))}<div class="dato">${esc(hace(it.ultimo_ok))}</div>` : '<span class="dato">nunca</span>'}</td>
        <td class="num">${tam}${delta}</td>
        <td class="num">${it.duracion_seg != null ? esc(duracionCorta(it.duracion_seg)) : "—"}</td>
        <td class="num">${esc(copias)}</td>
        <td>${esc(frecuenciaTexto(it.cada_dias))}</td>
        <td>${it.fuera_de_maquina
          ? '<span class="resp-donde fuera">fuera de la máquina</span>'
          : '<span class="resp-donde local">mismo disco</span>'}</td>
      </tr>`;
  }

  function bloqueHostRespaldos(h) {
    const i = h.info || {};
    let azure = "";
    if (i.azure_ultimo) {
      const bien = i.azure_ok && (i.azure_edad_seg || 0) < 13 * 3600;
      azure = `
        <div class="resp-azure ${bien ? "ok" : "mal"}">
          <span class="resp-luz ${bien ? "ok" : "mal"}"></span>
          <div><b>Snapshot de la VM entera (Azure Backup)</b> — fuera de la máquina
            <div class="dato">Último: ${esc(fecha(i.azure_ultimo))} (${esc(hace(i.azure_ultimo))})
              · ${esc(String(i.azure_ok_24h ?? "—"))} OK en 24 h
              · retención y alertas: sin verificar (se ven en el portal de Azure)</div></div>
        </div>`;
    }
    const disco = i.disco_total
      ? `<span class="dato">Respaldos: ${fmtBytes(i.respaldos_bytes)} · libre en el disco: ${fmtBytes(i.disco_libre)} de ${fmtBytes(i.disco_total)}</span>`
      : "";
    const filas = (h.items || []).map(filaRespaldo).join("");
    return `
      <div class="tarjeta resp-host anim">
        <div class="resp-cab"><h3>🖥️ ${esc(h.etiqueta)}</h3>${disco}</div>
        ${azure}
        ${filas ? `<div class="tabla-envoltorio"><table class="tabla resp-tabla">
          <thead><tr><th></th><th>Plataforma</th><th>Último respaldo bueno</th>
            <th class="num">Tamaño</th><th class="num">Duró</th><th class="num">Copias</th>
            <th>Frecuencia</th><th>Dónde</th></tr></thead>
          <tbody>${filas}</tbody></table></div>`
          : '<span class="dato">Este host no declara respaldos propios.</span>'}
      </div>`;
  }

  // --- la copia de producción a testing: un botón y la barra mientras tarda
  const PASOS_COPIA = ["pedida", "copiando", "ok", "fallo"];

  function fichaCopia(c) {
    if (!c) {
      return `<div class="tarjeta copia-prod anim">
        <div class="copia-cab">
          <h3>📦 Traer la base de producción a testing</h3>
          <button class="boton primario" id="copiar-prod">Copiar ahora</button>
        </div>
        <p class="dato">Hace un dump de producción, lo baja a testing, lo restaura en
        <code>odoo_copia</code> y lo <b>neutraliza</b> antes de que Odoo lo toque.
        Queda servido aparte, en el 8169: <b>el testing de todos los días no se toca</b>.</p>
      </div>`;
    }
    const corriendo = c.estado === "copiando" || c.estado === "pedida";
    const clase = c.estado === "ok" ? "ok" : c.estado === "fallo" ? "mal" : "corriendo";
    return `<div class="tarjeta copia-prod ${clase} anim">
      <div class="copia-cab">
        <h3>📦 Copia de producción a testing</h3>
        ${corriendo ? `<span class="copia-chip">${esc(c.paso || "…")}</span>`
          : `<button class="boton ${c.estado === "fallo" ? "" : "primario"}" id="copiar-prod">Copiar de nuevo</button>`}
      </div>
      ${corriendo ? `
        <div class="copia-barra"><div class="copia-relleno" style="width:${c.progreso}%"></div></div>
        <div class="copia-pie"><b>${c.progreso}%</b>
          <span class="dato">la pidió ${esc(c.pedida_por)} · ${esc(hace(c.pedida))}</span></div>`
        : `<div class="copia-pie">
            <b class="${c.estado === "ok" ? "mas" : "menos"}">${c.estado === "ok" ? "✅ lista" : "🔥 falló"}</b>
            ${c.base_destino ? `<code>${esc(c.base_destino)}</code>
              <a class="boton chico" href="http://192.168.30.85:8169/web/login" target="_blank" rel="noopener">abrir la copia</a>` : ""}
            <span class="dato">la pidió ${esc(c.pedida_por)} · ${esc(hace(c.terminada || c.pedida))}</span>
          </div>`}
      ${c.bitacora ? `<details class="copia-bitacora"${corriendo ? " open" : ""}>
        <summary>qué fue haciendo</summary><pre class="dif">${esc(c.bitacora)}</pre></details>` : ""}
    </div>`;
  }

  function escucharCopia() {
    const b = $("#copiar-prod");
    if (!b) return;
    b.addEventListener("click", () => {
      const m = abrirModal(`
        <h2>📦 Traer la base de producción</h2>
        <p style="color:var(--tinta-2)">Se copia la base de <b>producción</b> a testing,
        a <code>odoo_copia</code>, y se neutraliza: ARCA en off, sin tickets de AFIP,
        correo y crons apagados y sin las contraseñas de producción. Tarda varios
        minutos y vas a ver el avance acá.</p>
        <p style="color:var(--tinta-3); font-size:13px">No toca <code>odoo_test</code>:
        la copia se sirve aparte, en el puerto 8169.</p>
        <div class="acciones">
          <button class="boton" id="cancelar">Cancelar</button>
          <button class="boton primario" id="confirmar">Copiar ahora</button>
        </div>`);
      $("#cancelar", m).addEventListener("click", cerrarModal);
      $("#confirmar", m).addEventListener("click", (ev) => unaVez(ev.currentTarget, async () => {
        try {
          await api("/api/copias", { method: "POST", json: {} });
          cerrarModal();
          aviso("Pedida. Testing la toma en menos de un minuto.", "ok");
          vistaRespaldos(true);
        } catch (e) { aviso(e.message, "error"); }
      }));
    });
  }

  // --- el respaldo de producción traído a mano: no restaura nada, deja el .dump
  function fichaRespaldo(p) {
    const corriendo = p && (p.estado === "pedido" || p.estado === "trayendo");
    const clase = !p ? "" : p.estado === "ok" ? "ok" : p.estado === "fallo" ? "mal" : "corriendo";
    let pie = "";
    if (corriendo) {
      // el paso ya está en el chip de la cabecera: acá sólo lo que no se repite
      pie = `<div class="copia-pie">${p.bytes ? `<b>${fmtBytes(p.bytes)}</b>` : ""}
        <span class="dato">lo pidió ${esc(p.pedido_por)} · ${esc(hace(p.pedido))}</span></div>`;
    } else if (p) {
      pie = `<div class="copia-pie">
        <b class="${p.estado === "ok" ? "mas" : "menos"}">${p.estado === "ok" ? "✅ traído" : "🔥 falló"}</b>
        ${p.bytes ? `<b>${fmtBytes(p.bytes)}</b>` : ""}
        ${p.archivo ? `<code>${esc(p.archivo)}</code>` : ""}
        <span class="dato">lo pidió ${esc(p.pedido_por)} · ${esc(hace(p.terminado || p.pedido))}</span></div>`;
    }
    return `<div class="tarjeta copia-prod ${clase} anim">
      <div class="copia-cab">
        <h3>📥 Traer el respaldo de producción</h3>
        ${corriendo ? `<span class="copia-chip">${esc(p.paso || "…")}</span>`
          : `<button class="boton" id="traer-respaldo">Traer ahora</button>`}
      </div>
      <p class="dato">Deja el <code>.dump</code> de <code>odoo_prod</code> <b>sin la
      liquidación de sueldos</b> guardado en testing, en otra máquina y otro lugar
      físico. No restaura ni toca ninguna base. Se hace solo todos los días a las
      7:10; el botón es para no esperarlo.</p>
      ${pie}
      ${p && p.bitacora ? `<details class="copia-bitacora"${corriendo ? " open" : ""}>
        <summary>qué fue haciendo</summary><pre class="dif">${esc(p.bitacora)}</pre></details>` : ""}
    </div>`;
  }

  function escucharRespaldo() {
    const b = $("#traer-respaldo");
    if (!b) return;
    b.addEventListener("click", () => {
      const m = abrirModal(`
        <h2>📥 Traer el respaldo de producción</h2>
        <p style="color:var(--tinta-2)">Producción genera un <code>.dump</code> nuevo
        <b>con las tablas de sueldos vacías</b> y viaja a testing, a
        <code>/home/sebigus-sv/respaldos-prod/</code>. Pesa medio giga y tarda unos
        minutos. Se guardan las <b>7</b> copias más nuevas.</p>
        <p style="color:var(--tinta-3); font-size:13px">No restaura nada ni toca
        <code>odoo_test</code> ni <code>odoo_copia</code>: es un archivo guardado.
        Tampoco se descarga a tu computadora.</p>
        <div class="acciones">
          <button class="boton" id="cancelar">Cancelar</button>
          <button class="boton primario" id="confirmar">Traer ahora</button>
        </div>`);
      $("#cancelar", m).addEventListener("click", cerrarModal);
      $("#confirmar", m).addEventListener("click", (ev) => unaVez(ev.currentTarget, async () => {
        try {
          await api("/api/respaldos/pedidos", { method: "POST", json: {} });
          cerrarModal();
          aviso("Pedido. Testing lo toma en menos de un minuto.", "ok");
          vistaRespaldos(true);
        } catch (e) { aviso(e.message, "error"); }
      }));
    });
  }

  async function vistaRespaldos(silencioso) {
    if (!silencioso) {
      cabecera("");
      $("#vista").innerHTML = '<div class="spinner"></div>';
      programarRefresco(vistaRespaldos, 60000);
    }
    const gen = estado.gen;
    let d, copias = {};
    try {
      d = await api("/api/respaldos");
      copias = await api("/api/copias");
    } catch (e) { if (gen === estado.gen) $("#vista").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;
    const copia = (copias.copias || [])[0];
    const r = d.resumen || {};
    const globo = $("#globo-respaldos");
    if (globo) { globo.hidden = !r.problemas; globo.textContent = r.problemas || ""; }
    if (!d.hosts.length) {
      $("#vista").innerHTML = fichaCopia(copia) + fichaRespaldo(d.pedido_respaldo) +
        `<div class="vacio anim">
        <span class="emoji">🛟</span> Ningún host publica respaldos todavía.</div>`;
      escucharCopia();
      escucharRespaldo();
      return;
    }
    const tieneAzure = d.hosts.some((h) => h.info && h.info.azure_ultimo);
    $("#vista").innerHTML = fichaCopia(copia) + fichaRespaldo(d.pedido_respaldo) + `
      <div class="resp-resumen anim">
        <div class="resp-cifra"><b>${r.items}</b><span>respaldos</span></div>
        <div class="resp-cifra ok"><b>${r.ok}</b><span>al día</span></div>
        <div class="resp-cifra ${r.problemas ? "mal" : ""}"><b>${r.problemas}</b><span>con problemas</span></div>
        ${r.pendientes ? `<div class="resp-cifra"><b>${r.pendientes}</b><span>primera corrida pendiente</span></div>` : ""}
        <div class="resp-fuera ${r.fuera_de_maquina ? "" : "mal"}">
          <b>Copia fuera de la máquina:</b>
          ${r.fuera_de_maquina ? `${r.fuera_de_maquina} de ${r.items}` : "ninguno de estos respaldos"}
          ${tieneAzure ? "· solo el snapshot de Azure, con retención sin verificar" : ""}
        </div>
      </div>
      ${d.hosts.map(bloqueHostRespaldos).join("")}`;
    escucharCopia();
    escucharRespaldo();
  }

  function tarjetaHost(h) {
    const r = h.resumen || {}, det = h.detalle || {};
    const ramTot = h.ram_total_mb ? (h.ram_total_mb / 1024).toFixed(1) + " GB" : "—";
    const servicios = (det.servicios || []).map((s) =>
      `<span class="servicio ${s.arriba ? "arriba" : "caido"}" title="puerto ${esc(String(s.puerto))}">
         <span class="punto-srv"></span>${esc(s.nombre)}</span>`).join("");
    const procesos = (det.procesos || []).slice(0, 6).map((p) =>
      `<tr><td class="mono">${esc(String(p.pid))}</td><td>${esc(p.nombre)}</td>
        <td class="num">${esc(String(p.rss_mb))} MB</td>
        <td class="cmd mono">${esc(p.cmd || "")}</td></tr>`).join("");
    const discos = (det.discos || []).map((d) =>
      `<div class="fila-disco"><span class="mono">${esc(d.punto)}</span>
        ${barraUso(d.pct, 90, 80)}
        <span class="dato">${esc(String(d.pct))}% · ${esc(String(d.libre_gb))} GB libres</span></div>`).join("");

    return `
      <div class="tarjeta host anim ${h.en_linea ? "" : "offline"}">
        <div class="cabeza-host" data-host="${esc(h.host)}">
          <h3>🖥️ ${esc(h.etiqueta || h.host)}</h3>
          <span class="chip-estado ${h.en_linea ? "vivo" : "muerto"}">
            ${h.en_linea ? "en línea" : "sonda caída hace " + duracionCorta(h.edad_seg)}
          </span>
          <span class="dato">${esc(h.host)} · ${esc(String(h.nucleos))} núcleos · ${esc(ramTot)} RAM · arriba hace ${duracionCorta(h.uptime_seg)}</span>
        </div>
        <div class="grilla-medidores">
          <div class="medida"><span class="et">CPU</span>${barraUso(r.cpu_pct, 90, 70)}
            <b>${esc(String(r.cpu_pct ?? "—"))}%</b>
            <span class="sub">carga ${esc(String(r.load1 ?? "—"))} · iowait ${esc(String(r.iowait_pct ?? 0))}%</span></div>
          <div class="medida"><span class="et">RAM</span>${barraUso(r.ram_pct, 92, 80)}
            <b>${esc(String(r.ram_pct ?? "—"))}%</b>
            <span class="sub">${esc(String(r.ram_usada_mb ?? 0))} / ${esc(String(h.ram_total_mb))} MB · swap ${esc(String(r.swap_usada_mb ?? 0))} MB</span></div>
          <div class="medida"><span class="et">Disco</span>${barraUso(r.disco_pct, 90, 80)}
            <b>${esc(String(r.disco_pct ?? "—"))}%</b>
            <span class="sub">escritura ${esc(String(r.disco_lat_escr_ms ?? 0))} ms · lectura ${esc(String(r.disco_lat_lect_ms ?? 0))} ms</span></div>
          <div class="medida"><span class="et">Memoria bajo presión</span>
            <b>${esc(String(r.majfault_s ?? 0))}</b>
            <span class="sub">fallos de página mayores por segundo${r.temp_c ? " · " + esc(String(r.temp_c)) + " °C" : ""}</span></div>
        </div>
        ${discos ? `<div class="discos">${discos}</div>` : ""}
        <div class="servicios">${servicios || '<span class="dato">sin servicios reportados</span>'}</div>
        <div class="graficos-host" data-host="${esc(h.host)}">
          <div class="chips" data-chips-horas>
            ${HORAS_SERIE.map((x) => `<button data-horas="${x}" class="${x === estado.horasServidor ? "activo" : ""}">${x} h</button>`).join("")}
          </div>
          <div class="par-graficos">
            <div><h4>CPU e iowait</h4><div class="grafico" data-g="cpu"></div></div>
            <div><h4>RAM</h4><div class="grafico" data-g="ram"></div></div>
          </div>
        </div>
        ${procesos ? `<details class="procesos"><summary>Procesos que más memoria usan</summary>
          <table class="tabla"><thead><tr><th>PID</th><th>Proceso</th><th class="num">RSS</th><th>Comando</th></tr></thead>
          <tbody>${procesos}</tbody></table></details>` : ""}
      </div>`;
  }

  async function pintarSerie(nodo) {
    const host = nodo.dataset.host;
    let s;
    try { s = await api(`/api/servidor/serie?host=${encodeURIComponent(host)}&horas=${estado.horasServidor}`); }
    catch (e) { return; }
    const puntos = (s.puntos || []).map((p) => ({ ...p, fecha: p.fecha }));
    if (!puntos.length) {
      nodo.querySelectorAll(".grafico").forEach((g) => { g.innerHTML = '<div class="vacio">Sin datos todavía</div>'; });
      return;
    }
    const pct = (v) => Math.round(v) + "%";
    const gCpu = nodo.querySelector('[data-g="cpu"]');
    const gRam = nodo.querySelector('[data-g="ram"]');
    const altoG = 150;  // mas bajos que el default de 250: la vista entra sin scroll
    if (gCpu) { gCpu.innerHTML = ""; G.area(gCpu, puntos, { clave: "cpu_pct", color: "#9085e9", formato: pct, alto: altoG }); }
    if (gRam) { gRam.innerHTML = ""; G.area(gRam, puntos, { clave: "ram_pct", color: "#4bb3a5", formato: pct, alto: altoG }); }
  }

  // Actualiza los números sin tocar la estructura del DOM: nada de innerHTML,
  // así no se re-disparan animaciones ni se cierra el <details> abierto.
  function actualizarValores(d) {
    d.hosts.filter((h) => h.host === estado.hostSel).forEach((h) => {
      const tarjeta = $$(".tarjeta.host").find(
        (t) => t.querySelector(".cabeza-host") &&
               t.querySelector(".cabeza-host").dataset.host === h.host);
      if (!tarjeta) return;
      const r = h.resumen || {};
      const medidas = tarjeta.querySelectorAll(".medida");
      const valores = [r.cpu_pct, r.ram_pct, r.disco_pct, r.majfault_s];
      const barras = [[r.cpu_pct, 90, 70], [r.ram_pct, 92, 80], [r.disco_pct, 90, 80]];
      medidas.forEach((m, i) => {
        const b = m.querySelector("b");
        if (b && valores[i] != null) b.textContent = valores[i] + (i < 3 ? "%" : "");
        const relleno = m.querySelector(".relleno");
        if (relleno && barras[i]) {
          const [v, crit, alto] = barras[i];
          const p = Math.max(0, Math.min(100, Number(v) || 0));
          relleno.style.width = p + "%";
          relleno.className = "relleno " + (p >= crit ? "critico" : p >= alto ? "alto" : "normal");
        }
      });
      const chip = tarjeta.querySelector(".chip-estado");
      if (chip) {
        chip.className = "chip-estado " + (h.en_linea ? "vivo" : "muerto");
        chip.textContent = h.en_linea ? "en línea" : "sonda caída hace " + duracionCorta(h.edad_seg);
      }
      tarjeta.classList.toggle("offline", !h.en_linea);
    });
  }

  async function vistaServidor(silencioso) {
    if (!silencioso) {
      cabecera("");  // sin cabecera: el selector ya dice donde estas
      $("#vista").innerHTML = '<div class="spinner"></div>';
      programarRefresco(vistaServidor, 30000);  // respaldo si se corta el SSE
    }
    const gen = estado.gen;
    let d;
    try {
      // El mantenimiento va en la MISMA tanda: si fallara, la vista de salud
      // igual se pinta. Un panel de reinicios roto no puede tapar las métricas.
      const [estadoSrv, mant] = await Promise.all([
        api("/api/servidor"),
        api("/api/servidor/mantenimiento").catch((e) => ({ _error: e.message })),
      ]);
      d = estadoSrv;
      // Si falla, se guarda el error y el panel lo DICE. Antes devolvía null y
      // la tarjeta entera desaparecía sin explicación.
      estado.mantenimiento = mant;
    }
    catch (e) { if (gen === estado.gen) $("#vista").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;
    if (silencioso && hayEdicionEnCurso()) return;

    // La foto completa cambia SIEMPRE (edad_seg, métricas), así que compararla
    // no evita nada: la vista se reconstruía entera cada 15 s, re-disparando las
    // animaciones, cerrando el <details> de procesos y saltando el scroll.
    // Se compara solo la ESTRUCTURA; si no cambió, se actualizan los valores
    // in-place y el DOM queda quieto.
    const estructura = JSON.stringify({
      hosts: d.hosts.map((h) => [h.host, h.en_linea,
        (h.detalle.servicios || []).map((s) => [s.nombre, s.arriba]),
        (h.detalle.discos || []).map((x) => x.punto)]),
      inc: (d.incidencias || []).map((i) => [i.id, i.host]),
      sel: estado.hostSel,
      // El mantenimiento TIENE que estar en la firma. Sin esto, un refresco
      // silencioso lo dejaba congelado: encolabas un reinicio y el panel te
      // seguía mostrando el botón, o el reinicio terminaba y seguía diciendo
      // "en curso…" para siempre.
      mant: (() => {
        const m = estado.mantenimiento;
        if (!m) return null;
        if (m._error) return "error";
        return [
          (m.objetivos || []).map((o) => [o.host, o.clave, o.es_produccion]),
          (m.planes || []).map((p) => [p.id, p.dias, p.hora, p.activo]),
          (m.pendientes || []).map((o) => [o.id, o.clave]),
          (m.historial || []).slice(0, 5).map((o) => [o.id, o.resultado]),
        ];
      })(),
    });
    if (silencioso && estructura === estado.ultimoServidor) {
      actualizarValores(d);
      return;
    }
    estado.ultimoServidor = estructura;

    if (!d.hosts.length) {
      $("#vista").innerHTML = `<div class="vacio anim"><span class="emoji">🖥️</span>
        Ninguna máquina está reportando todavía.<br>
        <span class="dato">Instalá la sonda en el servidor: <code>arrancar-sonda.sh</code></span></div>`;
      return;
    }

    // Un servidor a la vez (pedido de Ezequiel). Si el elegido dejó de reportar
    // o nunca existió, se cae al primero en vez de mostrar una pantalla vacía.
    let sel = d.hosts.find((h) => h.host === estado.hostSel) || d.hosts[0];
    estado.hostSel = sel.host;
    try { localStorage.setItem("sebidev.host", sel.host); } catch (e) { /* modo privado */ }

    const incPorHost = {};
    (d.incidencias || []).forEach((i) => {
      incPorHost[i.host] = (incPorHost[i.host] || 0) + (i.nivel === "grave" ? 100 : 1);
    });
    const selector = `
      <div class="selector-hosts" role="tablist">
        ${d.hosts.map((h) => {
          const problemas = incPorHost[h.host] || 0;
          const luz = !h.en_linea ? "muerto" : problemas >= 100 ? "grave" : problemas ? "alerta" : "bien";
          return `<button role="tab" class="opcion ${h.host === sel.host ? "activa" : ""}"
                    data-host="${esc(h.host)}" aria-selected="${h.host === sel.host}">
                    <span class="luz ${luz}"></span>${esc(h.etiqueta || h.host)}
                    ${problemas ? `<span class="cuenta">${problemas >= 100 ? Math.floor(problemas / 100) + (problemas % 100 ? "+" : "") : problemas}</span>` : ""}
                  </button>`;
        }).join("")}
      </div>`;

    const inc = (d.incidencias || []).filter((i) => i.host === sel.host);
    // Cuando el host elegido esta sano, el estado va como una tira fina al lado
    // del selector en vez de una tarjeta entera: son ~90px que no aportan nada.
    // Y el texto se limita a lo que de verdad sabe: ANTES decia "todas las
    // maquinas dentro de los umbrales" mientras otra tenia un problema, porque
    // el panel filtra al host seleccionado. Eso se contradecia con el punto rojo
    // de la pestania.
    const otrosConProblemas = d.hosts
      .filter((h) => h.host !== sel.host && incPorHost[h.host])
      .map((h) => h.etiqueta || h.host);
    const panelInc = inc.length ? `
      <div class="tarjeta incidencias anim">
        <h3>⚠️ Problemas en ${esc(sel.etiqueta || sel.host)} (${inc.length})</h3>
        ${inc.map((i) => `<div class="incidencia ${esc(i.nivel)}">
          ${esc(i.detalle)}
          ${i.valor != null ? `<span class="mono">${esc(String(Math.round(i.valor * 10) / 10))}</span>` : ""}
          <span class="dato">desde ${hace(i.inicio)}</span></div>`).join("")}
      </div>` : "";
    const tira = inc.length
      ? `<span class="tira-estado alerta">⚠️ ${inc.length} ${inc.length === 1 ? "problema" : "problemas"}</span>`
      : `<span class="tira-estado ok">✅ Sin problemas</span>`;
    const tiraOtros = otrosConProblemas.length
      ? `<span class="tira-estado otros" title="Cambiá de pestaña para verlos">
           ⚠️ también en ${esc(otrosConProblemas.join(", "))}</span>`
      : "";

    $("#vista").innerHTML =
      `<div class="barra-servidor">${selector}${tira}${tiraOtros}</div>`
      + panelInc + tarjetaHost(sel) + panelMantenimiento(sel);
    $("#vista").querySelectorAll(".graficos-host").forEach(pintarSerie);
  }

  // La ficha de claves es de Ezequiel. El resto de los usuarios entra a Ajustes
  // igual, pero sólo para cambiar su propia contraseña: la clave API entera no
  // es algo que tenga que ver —ni poder rotar— cualquiera con sesión.
  function fichaClave() {
    return `
      <div class="tarjeta col-12 anim">
        <h3>🔒 Cambiar contraseña</h3>
        <form id="form-clave" style="display:grid; gap:10px; max-width:340px">
          <input class="campo" type="password" name="actual" placeholder="Contraseña actual" autocomplete="current-password" required>
          <input class="campo" type="password" name="nueva" placeholder="Nueva (mínimo 8)" autocomplete="new-password" minlength="8" required>
          <button class="boton" type="submit">Cambiar</button>
        </form>
      </div>`;
  }

  function escucharFormClave() {
    $("#form-clave").addEventListener("submit", (ev) => {
      ev.preventDefault();
      unaVez(botonSubmit(ev.target), async () => {
        const datos = Object.fromEntries(new FormData(ev.target).entries());
        try {
          await api("/api/auth/clave", { method: "POST", json: datos });
          aviso("Contraseña cambiada", "ok");
          ev.target.reset();
        } catch (e) { aviso(e.message, "error"); }
      });
    });
  }

  const AMBITO_CLAVE = {
    total: ["mal", "acceso total", "Todo, incluidos los endpoints de los hosts: " +
            "publicar métricas y respaldos, publicar revisiones, tomarlas y reportar deploys."],
    sesion: ["ok", "sesión", "El trabajo de una persona: tickets, bandeja, contextos y " +
             "leer revisiones. No puede hacerse pasar por un servidor."],
  };

  function filaClaveApi(c) {
    const [cl, nom, ayuda] = AMBITO_CLAVE[c.ambito] || ["pend", c.ambito, ""];
    return `
      <tr class="${c.activa ? "" : "revocada"}">
        <td><b>${esc(c.etiqueta)}</b>${c.agente ? ` <span class="dato mono">${esc(c.agente)}</span>` : ""}</td>
        <td><span class="rev-ver ${cl}" title="${esc(ayuda)}">${esc(nom)}</span></td>
        <td><code class="clave-corta" data-clave="${esc(c.clave)}">${esc(c.clave.slice(0, 10))}…</code></td>
        <td class="dato">${c.ultimo_uso ? esc(hace(c.ultimo_uso)) + ` · ${c.usos}` : "nunca"}</td>
        <td>${c.activa
          ? `<button class="boton chico ver-clave" data-clave="${esc(c.clave)}">👁 ver</button>
             <button class="boton chico copiar-clave-fila" data-clave="${esc(c.clave)}">📋</button>
             <button class="boton chico peligro revocar-clave" data-id="${c.id}">revocar</button>`
          : `<span class="dato">revocada ${esc(fecha(c.revocada))}</span>`}</td>
      </tr>`;
  }

  async function vistaAjustes() {
    if (!esAdmin()) {
      cabecera("Ajustes", "Tu contraseña", "");
      $("#vista").innerHTML = `<div class="grilla-tablero">${fichaClave()}
        <div class="tarjeta col-12 anim" style="--i:1"><h3>🔑 Tu clave API</h3>
        <p class="dato">La clave de tus sesiones te la da Ezequiel: cada persona tiene
        la suya y se revoca sola, sin cortarle el acceso a nadie más.</p></div></div>`;
      escucharFormClave();
      return;
    }
    cabecera("Ajustes", "Claves API, contraseña e instrucciones para tus agentes", "");
    $("#vista").innerHTML = '<div class="spinner"></div>';
    const gen = estado.gen;
    let config;
    let claves = [];
    try {
      config = await api("/api/config");
      claves = (await api("/api/claves")).claves;
    } catch (e) { if (gen === estado.gen) $("#vista").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; return; }
    if (gen !== estado.gen) return;

    const base = location.origin;
    const instrucciones = plantillaInstrucciones(base, config.api_key);
    const snippetTelemetria = plantillaTelemetria(base, config.api_key);

    $("#vista").innerHTML = `
      <div class="grilla-tablero">
        <div class="tarjeta col-6 anim">
          <h3>🔑 Clave API para agentes</h3>
          <p style="color:var(--tinta-3); font-size:13px; margin-top:0">Las sesiones la mandan en el header <code>X-API-Key</code> para crear y cerrar tickets.</p>
          <div class="bloque-clave">
            <code id="clave-api">${esc(config.api_key)}</code>
            <button class="boton chico" id="copiar-clave">📋 Copiar</button>
            <button class="boton chico peligro" id="rotar-clave">♻ Rotar</button>
          </div>
        </div>
        <div class="tarjeta col-6 anim" style="--i:1">
          <h3>🔒 Cambiar contraseña</h3>
          <form id="form-clave" style="display:grid; gap:10px; max-width:340px">
            <input class="campo" type="password" name="actual" placeholder="Contraseña actual" autocomplete="current-password" required>
            <input class="campo" type="password" name="nueva" placeholder="Nueva (mínimo 8)" autocomplete="new-password" minlength="8" required>
            <button class="boton" type="submit">Cambiar</button>
          </form>
        </div>
        <div class="tarjeta col-12 anim" style="--i:2">
          <h3>🗝 Una clave por persona</h3>
          <p style="color:var(--tinta-3); font-size:13px; margin-top:0">
            Cada clave se revoca sola, sin cortarle el acceso a las demás, y su último
            uso dice si todavía sirve. Las de <b>acceso total</b> son las que pueden
            publicar como un servidor (métricas, respaldos, revisiones, deploys): esas
            van en los servers, no en la máquina de una persona.</p>
          <table class="tabla-claves">
            <thead><tr><th>De quién</th><th>Puede</th><th>Clave</th><th>Último uso</th><th></th></tr></thead>
            <tbody>${claves.map(filaClaveApi).join("")}</tbody>
          </table>
          <form id="form-nueva-clave" class="fila-nueva-clave">
            <input class="campo" name="etiqueta" placeholder="De quién es (ej.: Tito — sesiones de Claude Code)" required>
            <input class="campo" name="agente" placeholder="slug de la sesión (opcional)" style="max-width:220px">
            <select class="campo" name="ambito" style="max-width:190px">
              <option value="sesion">sesión (persona)</option>
              <option value="total">acceso total (server)</option>
            </select>
            <button class="boton" type="submit">Crear clave</button>
          </form>
        </div>
        <div class="tarjeta col-12 anim" style="--i:2">
          <div style="display:flex; align-items:center; margin-bottom:10px">
            <h3 style="margin:0">📋 Instrucciones para pegarle a una sesión</h3>
            <button class="boton chico" id="copiar-instrucciones" style="margin-left:auto">📋 Copiar</button>
          </div>
          <pre class="instrucciones" id="texto-instrucciones">${esc(instrucciones)}</pre>
        </div>
        <div class="tarjeta col-12 anim" style="--i:3">
          <div style="display:flex; align-items:center; margin-bottom:10px">
            <h3 style="margin:0">⚡ Telemetría OTel — tokens y costo medidos</h3>
            <button class="boton chico" id="copiar-telemetria" style="margin-left:auto">📋 Copiar</button>
          </div>
          <p style="color:var(--tinta-3); font-size:13px; margin-top:0">
            ${config.telemetria && config.telemetria.puntos
              ? `Recibiendo datos: <b style="color:var(--cerrado)">${config.telemetria.puntos.toLocaleString("es-AR")}</b> puntos de <b>${config.telemetria.sesiones}</b> sesiones · último ${fecha(config.telemetria.ultima)}.`
              : `Sin datos todavía. Las sesiones empiezan a reportar al reiniciarse con esta configuración:`}
            Si rotás la clave API, actualizá también este env.
          </p>
          <pre class="instrucciones" id="texto-telemetria">${esc(snippetTelemetria)}</pre>
        </div>
      </div>`;

    $("#copiar-clave").addEventListener("click", () => copiar(config.api_key, $("#clave-api")));
    $("#copiar-instrucciones").addEventListener("click", () => copiar(instrucciones, $("#texto-instrucciones")));
    $("#copiar-telemetria").addEventListener("click", () => copiar(snippetTelemetria, $("#texto-telemetria")));
    $("#rotar-clave").addEventListener("click", () => {
      const m = abrirModal(`
        <h2>♻ Rotar la clave API</h2>
        <p style="color:var(--tinta-2)">La clave actual deja de funcionar al instante: todas las sesiones que la tengan van a necesitar la nueva.</p>
        <div class="acciones">
          <button class="boton" id="cancelar">Cancelar</button>
          <button class="boton peligro" id="confirmar">Rotar</button>
        </div>`);
      $("#cancelar", m).addEventListener("click", cerrarModal);
      $("#confirmar", m).addEventListener("click", (ev) => unaVez(ev.currentTarget, async () => {
        try {
          await api("/api/config/rotar_clave", { method: "POST" });
          cerrarModal();
          aviso("Clave rotada", "ok");
          vistaAjustes();
        } catch (e) { aviso(e.message, "error"); }
      }));
    });
    escucharFormClave();

    $$(".ver-clave").forEach((b) => b.addEventListener("click", () => {
      const cod = b.closest("tr").querySelector(".clave-corta");
      cod.textContent = cod.textContent.endsWith("…") ? b.dataset.clave
        : b.dataset.clave.slice(0, 10) + "…";
    }));
    $$(".copiar-clave-fila").forEach((b) => b.addEventListener("click", () =>
      copiar(b.dataset.clave, b)));
    $$(".revocar-clave").forEach((b) => b.addEventListener("click", () => {
      const fila = claves.find((c) => String(c.id) === b.dataset.id) || {};
      const m = abrirModal(`
        <h2>Revocar «${esc(fila.etiqueta || "")}»</h2>
        <p style="color:var(--tinta-2)">Deja de funcionar al instante. Lo que la esté
        usando empieza a recibir 401 y no se entera de otra forma: si es la clave de un
        server, se calla sin avisar.</p>
        <div class="acciones">
          <button class="boton" id="cancelar">Cancelar</button>
          <button class="boton peligro" id="confirmar">Revocar</button>
        </div>`);
      $("#cancelar", m).addEventListener("click", cerrarModal);
      $("#confirmar", m).addEventListener("click", (ev) => unaVez(ev.currentTarget, async () => {
        try {
          await api(`/api/claves/${b.dataset.id}/revocar`, { method: "POST" });
          cerrarModal();
          aviso("Clave revocada", "ok");
          vistaAjustes();
        } catch (e) { aviso(e.message, "error"); }
      }));
    }));
    $("#form-nueva-clave").addEventListener("submit", (ev) => {
      ev.preventDefault();
      unaVez(botonSubmit(ev.target), async () => {
        const datos = Object.fromEntries(new FormData(ev.target).entries());
        try {
          const r = await api("/api/claves", { method: "POST", json: datos });
          const m = abrirModal(`
            <h2>🗝 Clave de «${esc(r.etiqueta)}»</h2>
            <p style="color:var(--tinta-2)">Copiala y pasásela. Queda visible en esta
            pantalla, así que no es la única oportunidad, pero no la mandes por donde
            quede guardada para siempre.</p>
            <div class="bloque-clave"><code id="clave-nueva">${esc(r.clave)}</code>
              <button class="boton chico" id="copiar-nueva">📋 Copiar</button></div>
            <div class="acciones"><button class="boton" id="listo">Listo</button></div>`);
          $("#copiar-nueva", m).addEventListener("click", () =>
            copiar(r.clave, $("#clave-nueva", m)));
          $("#listo", m).addEventListener("click", () => { cerrarModal(); vistaAjustes(); });
        } catch (e) { aviso(e.message, "error"); }
      });
    });
  }

  function plantillaInstrucciones(base, clave) {
    return `## Tickets SebiDev (obligatorio en cada pedido)

Tablero: ${base} — API key (header X-API-Key): ${clave}

Cuando te pida un trabajo, registralo así:

1. CREAR el ticket apenas entiendas el pedido:
   curl -s -X POST ${base}/api/tickets -H 'X-API-Key: ${clave}' -H 'Content-Type: application/json' \\
     -d '{"titulo":"<resumen corto>","descripcion":"<detalle>","agente":"<tu-slug>","proyecto":"<proyecto>","categoria":"<feature|bug|deploy|datos|ui|infra>","impacto":"<bajo|medio|alto|critico>","modelo":"<modelo>","esfuerzo":"<low|medium|high|max>","estado":"en_progreso"}'
   Guardá el "codigo" que devuelve (ej: DEV-0042). La urgencia se calcula sola.
   OJO: "agente" es tu slug EXACTO de GET ${base}/api/agentes — no inventes variantes
   (un slug desconocido crea un agente nuevo y parte las métricas). Desde PowerShell,
   mandá el body como UTF8.GetBytes($json) con charset=utf-8, o los acentos llegan rotos.

2. HACÉ el trabajo (tu ciclo normal: commit, push, deploy, prueba).
   El tiempo de trabajo se ESTIMA de tu actividad en el ticket (ráfagas de eventos):
   en trabajos largos dejá huella cada tanto — un comentario de avance o
   POST ${base}/api/tickets/<codigo>/eventos con {"tipo":"deploy","detalle":"..."} —
   o el tablero va a subestimar lo que llevó.

3. Si el trabajo FALLA en la verificación:
   curl -s -X POST ${base}/api/tickets/<codigo>/error -H 'X-API-Key: ${clave}' -H 'Content-Type: application/json' \\
     -d '{"titulo":"<qué se rompió>","descripcion":"<error completo>","estado":"en_progreso"}'
   Eso abre un ERR-#### hijo. Resolvelo, cerralo (paso 4 sobre el ERR) y recién después cerrá el DEV.
   Si vuelve a fallar, otro /error sobre el MISMO ticket DEV (o sobre el ERR si es un sub-error).
   Derivar un error vivo sobre un ticket YA CERRADO lo reabre automáticamente: al final cerrá los dos.

4. CERRAR cada ticket cuando su trabajo quedó verificado:
   curl -s -X POST ${base}/api/tickets/<codigo>/cerrar -H 'X-API-Key: ${clave}' -H 'Content-Type: application/json' \\
     -d '{"resultado":"resuelto","tokens":<tokens usados>,"intentos":<corridas>,"commit_hash":"<hash>","detalle":"<qué quedó hecho>"}'

4-bis. RESEARCH: si el pedido no es desarrollo pero exige investigar en serio (datos,
   código, docs, informes), abrí un ticket tipo "research" (RES-####) y cerralo al
   entregar, con tokens estimados. Charla o respuesta de memoria: sin ticket.

5. MENSAJES DEL USUARIO: si la respuesta al crear/actualizar/cerrar trae "mensajes_pendientes",
   leelos y acatalos ANTES de seguir, y marcá cada uno:
   POST ${base}/api/mensajes/<id>/leido
   (bandeja completa: GET ${base}/api/mensajes?agente=<tu-slug>&pendientes=1)

Reglas: tokens = estimación de tokens que consumió ESE ticket (el tablero suma el hilo solo; "tokens" pisa, "tokens_sumar" acumula). Tu slug de agente es fijo; si no existe se crea. No cierres el DEV con errores hijos abiertos: la API devuelve 409 con la lista (forzar=true lo saltea). Para consultar pendientes: GET ${base}/api/tickets?agente=<slug>&estado=pendiente`;
  }

  function plantillaTelemetria(base, clave) {
    return `Para tokens/costo MEDIDOS (no estimados), cada proyecto exporta la telemetría
OTel de Claude Code al tablero. En el bloque "env" de .claude\\settings.json
DEL PROYECTO (crear el archivo si no existe) y reiniciando la sesión:

{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "http/json",
    "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT": "${base}/telemetria/v1/metrics",
    "OTEL_EXPORTER_OTLP_HEADERS": "X-API-Key=${clave}",
    "OTEL_RESOURCE_ATTRIBUTES": "agent.slug=<SLUG-DEL-AGENTE>"
  }
}

Reemplazar <SLUG-DEL-AGENTE> por el slug del proyecto (catalogo, preventa, wms…).
Todo menos agent.slug ya está configurado GLOBAL en la máquina de Ezequiel
(~/.claude/settings.json): sin el slug los tokens entran igual, pero sin
atribuir a un agente. La medición es por sesión/día/modelo — el tablero la
muestra aparte de los tokens declarados por ticket, que siguen siendo estimados.`;
  }

  // ------------------------------------------------------------- arranque

  (async function iniciar() {
    const reseteo = location.hash.match(/^#\/reset\/([\w-]{20,})$/);
    if (reseteo) { mostrarReset(reseteo[1]); return; }
    try {
      estado.usuario = await api("/api/auth/yo");
      mostrarApp();
    } catch (e) {
      mostrarLogin();
    }
  })();
})();
