# Dinex Report Backend

## Arquitectura

```
Browser → Vercel (frontend) → Render (backend FastAPI) → Cloudflare Tunnel → PC Oficina → Oracle
```

---

## 1. Subir a GitHub

```bash
git init
git add .
git commit -m "dinex backend v1"
git remote add origin https://github.com/TU_USUARIO/dinex-backend.git
git push -u origin main
```

---

## 2. Deploy en Render

1. Ir a https://render.com → New → Web Service
2. Conectar el repo de GitHub
3. Configurar:
   - **Name:** dinex-backend
   - **Runtime:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
4. Variables de entorno (en Render → Environment):
   ```
   DB_USER=higarcia
   DB_PASS=higarcia
   DB_HOST=localhost       ← este cambia cuando instales el túnel
   DB_PORT=1521
   DB_SERVICE=central
   ```
5. Deploy → copiar la URL (ej: https://dinex-backend.onrender.com)

---

## 3. Instalar Cloudflare Tunnel en la PC de oficina

La PC de oficina actúa como puente entre Render e Oracle.

### Instalar cloudflared (Windows)

1. Descargar: https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
2. Renombrar a `cloudflared.exe` y moverlo a `C:\cloudflared\`
3. Abrir CMD como **Administrador** en `C:\cloudflared\`

### Configurar el túnel TCP

```cmd
cloudflared.exe access tcp --hostname oracle.dinex.nexocorp.com.bo --url tcp://10.1.100.19:1521
```

Esto crea un túnel donde:
- `oracle.dinex.nexocorp.com.bo` → accesible desde Render
- apunta a `10.1.100.19:1521` en la red interna

### Alternativa más simple (ngrok)

Si no tenés cuenta Cloudflare:

1. Descargar ngrok: https://ngrok.com/download
2. Registrarse gratis en ngrok.com → copiar authtoken
3. En CMD:
   ```cmd
   ngrok config add-authtoken TU_TOKEN
   ngrok tcp 10.1.100.19:1521
   ```
4. ngrok te da algo como: `tcp://0.tcp.ngrok.io:12345`
5. En Render, actualizar las variables:
   ```
   DB_HOST=0.tcp.ngrok.io
   DB_PORT=12345
   ```

---

## 4. Verificar que funciona

Abrir en el browser:
```
https://dinex-backend.onrender.com/health
```

Debe devolver:
```json
{"status": "ok", "oracle": "connected"}
```

---

## 5. Endpoints disponibles

| Endpoint | Descripción |
|---|---|
| GET /health | Estado de la conexión |
| GET /api/resumen | KPIs por mes |
| GET /api/venta-dia | Venta diaria |
| GET /api/top-productos | Top N productos |
| GET /api/ciudades | Venta por ciudad |
| GET /api/categorias | Venta por categoría |
| GET /api/participacion | Turno y tipo envío |
| GET /api/bodegas | Lista de bodegas |
| POST /api/campana | Análisis por SKUs |
| GET /api/filtros | Opciones de filtros |

Docs interactivos: `https://dinex-backend.onrender.com/docs`
