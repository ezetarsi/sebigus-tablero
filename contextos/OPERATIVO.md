# Contexto OPERATIVO — se mudó al tablero

**La fuente de verdad ya no es este archivo**: los contextos se editan desde el
tablero (menú **Contextos**) y se leen por API. Traé la versión vigente con:

```bash
curl -s https://tickets.sebigus.com.ar/api/contextos/OPERATIVO -H 'X-API-Key: CLAVE'
```

Para ampliarlo: `PUT /api/contextos/OPERATIVO` con
`{"contenido": "<markdown COMPLETO>", "agente": "<tu-slug>"}` — cada guardado
archiva la versión anterior. Nunca lo reemplaces por un texto más corto sin razón.
