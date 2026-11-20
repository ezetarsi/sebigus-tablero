/* Gráficos SVG del tablero, sin librerías. Paleta y reglas: skill dataviz
   (pasos oscuros validados para daltonismo; una sola escala por gráfico;
   leyenda para ≥2 series; separación de 2px entre rellenos apilados). */
(function () {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";
  const tooltip = () => document.getElementById("tooltip-grafico");

  // Los datos que vienen de la API (nombres/emojis de agentes) pueden entrar a
  // innerHTML: se escapan SIEMPRE, igual que en app.js.
  const esc = (texto) => String(texto == null ? "" : texto)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

  // ---------------------------------------------------------------- formato

  const fmtNum = (n) => new Intl.NumberFormat("es-AR").format(Math.round(n || 0));

  function fmtTokens(n) {
    n = n || 0;
    if (n >= 1e6) return (n / 1e6).toLocaleString("es-AR", { maximumFractionDigits: 1 }) + " M";
    if (n >= 1e3) return (n / 1e3).toLocaleString("es-AR", { maximumFractionDigits: 1 }) + " k";
    return String(Math.round(n));
  }

  function fmtDur(seg) {
    if (seg == null) return "—";
    seg = Math.round(seg);
    if (seg < 60) return seg + " s";
    const m = Math.floor(seg / 60);
    if (m < 60) return m + " min";
    const h = Math.floor(m / 60);
    if (h < 48) return h + " h " + (m % 60 ? (m % 60) + " m" : "").trim();
    return Math.floor(h / 24) + " d " + (h % 24) + " h";
  }

  function fmtFechaCorta(iso) {
    // Llegan dos formas: 'YYYY-MM-DD' (series de tickets) y 'YYYY-MM-DD HH:MM'
    // (serie del servidor). El split("-") pelado devolvía "03 17:00/09".
    const s = String(iso || "");
    const [, m, d] = s.slice(0, 10).split("-");
    if (!d) return s;
    return s.length > 10 ? `${d}/${m} ${s.slice(11, 16)}` : `${d}/${m}`;
  }

  // ---------------------------------------------------------------- tooltip

  function mostrarTooltip(ev, html) {
    const t = tooltip();
    t.innerHTML = html;
    t.hidden = false;
    const margen = 14;
    let x = ev.clientX + margen;
    let y = ev.clientY - 10;
    const r = t.getBoundingClientRect();
    if (x + r.width > window.innerWidth - 8) x = ev.clientX - r.width - margen;
    if (y + r.height > window.innerHeight - 8) y = window.innerHeight - r.height - 8;
    t.style.left = x + "px";
    t.style.top = y + "px";
  }

  function ocultarTooltip() {
    tooltip().hidden = true;
  }

  // ------------------------------------------------------------- utilidades

  function el(nombre, atributos, padre) {
    const nodo = document.createElementNS(NS, nombre);
    for (const [k, v] of Object.entries(atributos || {})) nodo.setAttribute(k, v);
    if (padre) padre.appendChild(nodo);
    return nodo;
  }

  function techoLindo(max) {
    if (max <= 0) return 4;
    const potencia = Math.pow(10, Math.floor(Math.log10(max)));
    for (const m of [1, 2, 2.5, 5, 10]) {
      if (m * potencia >= max) return m * potencia;
    }
    return 10 * potencia;
  }

  function baseSvg(cont, alto) {
    cont.innerHTML = "";
    const ancho = 640;
    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, role: "img" });
    cont.appendChild(svg);
    return { svg, ancho };
  }

  const reducido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // --------------------------------------------- barras apiladas (por día)

  // datos: [{fecha, ...claves}], series: [{clave, nombre, color}]
  function barrasApiladas(cont, datos, series) {
    const alto = 250, mIzq = 34, mDer = 6, mArr = 10, mAbj = 26;
    const { svg, ancho } = baseSvg(cont, alto);
    const plotW = ancho - mIzq - mDer, plotH = alto - mArr - mAbj;

    const totales = datos.map((d) => series.reduce((s, se) => s + (d[se.clave] || 0), 0));
    const maxY = techoLindo(Math.max(...totales, 1));
    const y = (v) => mArr + plotH - (v / maxY) * plotH;

    for (let i = 0; i <= 3; i++) {
      const v = (maxY / 3) * i;
      el("line", { x1: mIzq, x2: ancho - mDer, y1: y(v), y2: y(v), class: i ? "grilla" : "eje" }, svg);
      if (i) el("text", { x: mIzq - 6, y: y(v) + 4, "text-anchor": "end" }, svg).textContent = fmtNum(v);
    }

    const paso = plotW / datos.length;
    const anchoBarra = Math.min(paso * 0.62, 34);
    const cadaEtiqueta = Math.ceil(datos.length / 7);

    datos.forEach((d, i) => {
      const xC = mIzq + paso * i + paso / 2;
      if (i % cadaEtiqueta === 0) {
        el("text", { x: xC, y: alto - 8, "text-anchor": "middle" }, svg).textContent = fmtFechaCorta(d.fecha);
      }
      let acumulado = 0;
      const segmentos = series.map((s) => ({ s, v: d[s.clave] || 0 })).filter((x) => x.v > 0);
      segmentos.forEach(({ s, v }, j) => {
        const esTope = j === segmentos.length - 1;
        const y1 = y(acumulado + v), y0 = y(acumulado);
        const hFinal = Math.max(y0 - y1 - (j > 0 ? 2 : 0), 1.5); // 2px de aire entre rellenos
        const rect = el("rect", {
          x: xC - anchoBarra / 2,
          width: anchoBarra,
          fill: s.color,
          rx: esTope ? 3.5 : 0,
          y: reducido ? y1 : y(acumulado),
          height: reducido ? hFinal : 0,
        }, svg);
        if (!reducido) {
          rect.style.transition = `y .55s cubic-bezier(.2,.7,.2,1) ${i * 14}ms, height .55s cubic-bezier(.2,.7,.2,1) ${i * 14}ms`;
          requestAnimationFrame(() => requestAnimationFrame(() => {
            rect.setAttribute("y", y1);
            rect.setAttribute("height", hFinal);
          }));
        }
        acumulado += v;
      });

      const zona = el("rect", {
        x: mIzq + paso * i, y: mArr, width: paso, height: plotH, fill: "transparent",
      }, svg);
      zona.addEventListener("mousemove", (ev) => {
        const filas = series.map((s) =>
          `<div class="t-fila"><span class="muestra" style="background:${s.color}"></span>${s.nombre}: <b>${fmtNum(d[s.clave] || 0)}</b></div>`
        ).join("");
        mostrarTooltip(ev, `<div class="t-titulo">${fmtFechaCorta(d.fecha)}</div>${filas}`);
      });
      zona.addEventListener("mouseleave", ocultarTooltip);
    });

    const leyenda = document.createElement("div");
    leyenda.className = "leyenda";
    leyenda.innerHTML = series.map((s) =>
      `<span class="item"><span class="muestra" style="background:${s.color}"></span>${s.nombre}</span>`
    ).join("");
    cont.appendChild(leyenda);
  }

  // -------------------------------------------------- área (tokens por día)

  function area(cont, datos, opciones) {
    const { clave, color, formato = fmtTokens } = opciones;
    // El alto es opcional: el monitor de servidor los quiere mas bajos para que
    // toda la vista entre en pantalla sin scrollear.
    const alto = (opciones && opciones.alto) || 250;
    const mIzq = 44, mDer = 8, mArr = 12, mAbj = 26;
    const { svg, ancho } = baseSvg(cont, alto);
    const plotW = ancho - mIzq - mDer, plotH = alto - mArr - mAbj;

    const maxY = techoLindo(Math.max(...datos.map((d) => d[clave] || 0), 1));
    const x = (i) => mIzq + (datos.length === 1 ? plotW / 2 : (i / (datos.length - 1)) * plotW);
    const y = (v) => mArr + plotH - (v / maxY) * plotH;

    for (let i = 0; i <= 3; i++) {
      const v = (maxY / 3) * i;
      el("line", { x1: mIzq, x2: ancho - mDer, y1: y(v), y2: y(v), class: i ? "grilla" : "eje" }, svg);
      if (i) el("text", { x: mIzq - 6, y: y(v) + 4, "text-anchor": "end" }, svg).textContent = formato(v);
    }
    const cadaEtiqueta = Math.ceil(datos.length / 7);
    datos.forEach((d, i) => {
      if (i % cadaEtiqueta === 0) {
        el("text", { x: x(i), y: alto - 8, "text-anchor": "middle" }, svg).textContent = fmtFechaCorta(d.fecha);
      }
    });

    const puntos = datos.map((d, i) => [x(i), y(d[clave] || 0)]);
    let dLinea = "";
    puntos.forEach(([px, py], i) => {
      if (!i) { dLinea = `M ${px} ${py}`; return; }
      const [ax, ay] = puntos[i - 1];
      const cx = (ax + px) / 2;
      dLinea += ` C ${cx} ${ay}, ${cx} ${py}, ${px} ${py}`;
    });

    const idGrad = "grad-" + Math.floor(Math.random() * 1e9);
    const defs = el("defs", {}, svg);
    const grad = el("linearGradient", { id: idGrad, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    el("stop", { offset: "0%", "stop-color": color, "stop-opacity": 0.32 }, grad);
    el("stop", { offset: "100%", "stop-color": color, "stop-opacity": 0 }, grad);

    const areaPath = el("path", {
      d: `${dLinea} L ${x(datos.length - 1)} ${y(0)} L ${x(0)} ${y(0)} Z`,
      fill: `url(#${idGrad})`,
      opacity: reducido ? 1 : 0,
    }, svg);
    const linea = el("path", { d: dLinea, fill: "none", stroke: color, "stroke-width": 2.2, "stroke-linecap": "round" }, svg);
    if (!reducido) {
      const largo = linea.getTotalLength();
      linea.style.strokeDasharray = largo;
      linea.style.strokeDashoffset = largo;
      linea.style.transition = "stroke-dashoffset 1s cubic-bezier(.4,0,.2,1)";
      areaPath.style.transition = "opacity .7s ease .45s";
      requestAnimationFrame(() => requestAnimationFrame(() => {
        linea.style.strokeDashoffset = 0;
        areaPath.setAttribute("opacity", 1);
      }));
    }

    const cursor = el("g", { opacity: 0 }, svg);
    el("line", { y1: mArr, y2: mArr + plotH, stroke: "rgba(255,255,255,.18)", "stroke-dasharray": "3 3" }, cursor);
    const puntoCursor = el("circle", { r: 4.5, fill: color, stroke: "var(--superficie)", "stroke-width": 2 }, cursor);

    const zona = el("rect", { x: mIzq, y: mArr, width: plotW, height: plotH, fill: "transparent" }, svg);
    zona.addEventListener("mousemove", (ev) => {
      const caja = svg.getBoundingClientRect();
      const rel = ((ev.clientX - caja.left) / caja.width) * ancho;
      const i = Math.max(0, Math.min(datos.length - 1, Math.round(((rel - mIzq) / plotW) * (datos.length - 1))));
      cursor.setAttribute("opacity", 1);
      cursor.querySelector("line").setAttribute("x1", x(i));
      cursor.querySelector("line").setAttribute("x2", x(i));
      puntoCursor.setAttribute("cx", x(i));
      puntoCursor.setAttribute("cy", y(datos[i][clave] || 0));
      mostrarTooltip(ev,
        `<div class="t-titulo">${fmtFechaCorta(datos[i].fecha)}</div>` +
        `<div class="t-fila"><span class="muestra" style="background:${color}"></span><b>${formato(datos[i][clave] || 0)}</b></div>`);
    });
    zona.addEventListener("mouseleave", () => { cursor.setAttribute("opacity", 0); ocultarTooltip(); });
  }

  // ------------------------------------------------------- dona (por estado)

  function dona(cont, items, opciones) {
    const total = items.reduce((s, x) => s + x.valor, 0);
    cont.innerHTML = "";
    const caja = document.createElement("div");
    // justify-content:center para que la rueda quede centrada en la tarjeta:
    // sin esto quedaba pegada a la izquierda y, cuando la leyenda envolvia,
    // se veia descentrada.
    caja.style.cssText = "display:flex; align-items:center; justify-content:center; gap:22px; flex-wrap:wrap";
    cont.appendChild(caja);

    const tam = 190, r = 74, grosor = 26, c = tam / 2;
    const svg = el("svg", { viewBox: `0 0 ${tam} ${tam}` });
    svg.style.cssText = "width:190px; flex:0 0 auto";
    caja.appendChild(svg);
    const circunferencia = 2 * Math.PI * r;
    const gapPx = total > 0 ? 3 : 0;

    let anguloAcum = -90;
    items.forEach((item, idx) => {
      if (!item.valor) return;
      const frac = item.valor / total;
      // Piso VISIBLE, no 2px: con distribuciones muy desparejas (96% cerrado)
      // los estados chicos quedaban invisibles y la rueda parecia de un color
      // solo. La leyenda y el tooltip siguen con los numeros exactos.
      const largoFinal = Math.max(frac * circunferencia - gapPx, 8);
      // Cap redondo solo si el arco da para lucirlo: con astillas, los dos
      // extremos redondeados se pisan y el segmento se ve deformado.
      const cap = largoFinal > grosor * 1.5 ? "round" : "butt";
      const circ = el("circle", {
        cx: c, cy: c, r,
        fill: "none",
        stroke: item.color,
        "stroke-width": grosor,
        "stroke-linecap": cap,
        "stroke-dasharray": `${reducido ? largoFinal : 0.01} ${circunferencia}`,
        transform: `rotate(${anguloAcum} ${c} ${c})`,
      }, svg);
      if (!reducido) {
        circ.style.transition = `stroke-dasharray .8s cubic-bezier(.2,.7,.2,1) ${idx * 120}ms`;
        requestAnimationFrame(() => requestAnimationFrame(() => {
          circ.setAttribute("stroke-dasharray", `${largoFinal} ${circunferencia}`);
        }));
      }
      circ.addEventListener("mousemove", (ev) => mostrarTooltip(ev,
        `<div class="t-fila"><span class="muestra" style="background:${item.color}"></span>${item.nombre}: <b>${fmtNum(item.valor)}</b> (${Math.round(frac * 100)}%)</div>`));
      circ.addEventListener("mouseleave", ocultarTooltip);
      if (opciones && opciones.alClick) {
        circ.style.cursor = "pointer";
        circ.addEventListener("click", () => { ocultarTooltip(); opciones.alClick(item); });
      }
      anguloAcum += frac * 360;
    });

    el("text", { x: c, y: c - 4, "text-anchor": "middle", style: "font-size:26px; font-weight:750; fill: var(--tinta)" }, svg)
      .textContent = fmtNum(total);
    el("text", { x: c, y: c + 16, "text-anchor": "middle" }, svg).textContent = (opciones && opciones.etiqueta) || "tickets";

    const leyenda = document.createElement("div");
    leyenda.className = "leyenda";
    leyenda.style.cssText = "flex-direction:column; gap:9px; margin-top:0; flex:0 1 auto";
    leyenda.innerHTML = items.map((x) =>
      `<span class="item"><span class="muestra" style="background:${x.color}"></span>${x.nombre} <b style="margin-left:4px">${fmtNum(x.valor)}</b></span>`
    ).join("");
    caja.appendChild(leyenda);
  }

  // ------------------------------------------- barras horizontales (agentes)

  function barrasH(cont, items, opciones) {
    const formato = (opciones && opciones.formato) || fmtNum;
    const color = (opciones && opciones.color) || "#3987e5";
    cont.innerHTML = "";
    if (!items.length) {
      cont.innerHTML = '<div class="vacio" style="padding:20px">Sin datos todavía</div>';
      return;
    }
    const max = Math.max(...items.map((x) => x.valor), 1);
    items.forEach((item, i) => {
      const fila = document.createElement("div");
      fila.style.cssText = "display:grid; grid-template-columns: 150px 1fr 58px; gap:10px; align-items:center; margin-bottom:10px";
      const pct = Math.max((item.valor / max) * 100, 1.5);
      fila.innerHTML =
        `<div style="font-size:13px; color:var(--tinta-2); overflow:hidden; text-overflow:ellipsis; white-space:nowrap">${item.emoji ? esc(item.emoji) + " " : ""}${esc(item.etiqueta)}</div>` +
        `<div style="background:var(--superficie); border-radius:99px; height:12px; overflow:hidden">` +
        `<div class="barra-h" style="height:100%; border-radius:99px; width:${reducido ? pct : 0}%; background:${item.color || color}; transition:width .7s cubic-bezier(.2,.7,.2,1) ${i * 70}ms"></div></div>` +
        `<div style="font-size:13px; font-weight:650; text-align:right; font-variant-numeric:tabular-nums">${formato(item.valor)}</div>`;
      cont.appendChild(fila);
      if (opciones && opciones.alClick) {
        fila.style.cursor = "pointer";
        fila.title = "Ver los tickets de este agente";
        fila.addEventListener("click", () => opciones.alClick(item));
      }
      if (!reducido) {
        requestAnimationFrame(() => requestAnimationFrame(() => {
          fila.querySelector(".barra-h").style.width = pct + "%";
        }));
      }
    });
  }

  // ------------------------------------------------------ contador animado

  function contarHasta(nodo, valor, formato) {
    formato = formato || fmtNum;
    if (reducido) { nodo.textContent = formato(valor); return; }
    const dur = 900, inicio = performance.now();
    function paso(t) {
      const p = Math.min((t - inicio) / dur, 1);
      const suavizado = 1 - Math.pow(1 - p, 3);
      nodo.textContent = formato(valor * suavizado);
      if (p < 1) requestAnimationFrame(paso);
    }
    requestAnimationFrame(paso);
  }

  window.Graficos = { barrasApiladas, area, dona, barrasH, contarHasta };
  window.Fmt = { num: fmtNum, tokens: fmtTokens, dur: fmtDur, fechaCorta: fmtFechaCorta };
})();
