# App Facturas — Frontend

Interfaz web de facturación (React + Vite): login, listado de facturas, facturación (por pasos en
celular), pagos y forma de pago del saldo. Modo claro y oscuro.

## Desarrollo

```bash
npm install
npm run dev          # http://localhost:5173 (las llamadas a /api van al backend local :8000)
```

Para usar otro backend en desarrollo: `set API_PROXY=https://app-facturas-backend.vercel.app` y
luego `npm run dev`.

## Producción (Vercel)

`vercel.json` hace todo, **sin variables de entorno**:

* `/api/*` se reenvía al backend `https://app-facturas-backend.vercel.app` (mismo dominio para el
  navegador: no hace falta configurar CORS en el backend).
* Cualquier otra ruta sirve `index.html`, para que funcionen los enlaces directos y recargar
  páginas como `/invoices/12`.
* Cabeceras de seguridad y caché larga para `/assets`.

Si el backend cambia de URL, se actualiza el destino de la primera regla en `vercel.json`.

Build: `npm run build` (carpeta `dist/`). Vercel lo detecta solo (preset Vite).
