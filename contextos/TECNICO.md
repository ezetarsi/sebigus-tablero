# Contexto TECNICO — se mudó al tablero

**La fuente de verdad ya no es este archivo** (tu última versión, con los hallazgos
de ERR-0088 incluidos, ya está subida): los contextos se editan desde el tablero
(menú **Contextos**) y se leen por API. Traé la versión vigente con:

```bash
curl -s https://tickets.sebigus.com.ar/api/contextos/TECNICO -H 'X-API-Key: CLAVE'
```

Para ampliarlo: `PUT /api/contextos/TECNICO` con
`{"contenido": "<markdown COMPLETO>", "agente": "<tu-slug>"}` — cada guardado
archiva la versión anterior. Nunca lo reemplaces por un texto más corto sin razón.
