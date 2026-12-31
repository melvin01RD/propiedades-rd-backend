# Runbook: Deploy

## Backend (Railway)

### Primera vez
1. Crear proyecto en Railway
2. Agregar servicio PostgreSQL → habilitar PostGIS: `CREATE EXTENSION IF NOT EXISTS postgis;`
3. Agregar servicio Redis
4. Conectar el repo de GitHub al servicio de backend
5. Configurar variables de entorno (ver `.env.example`)

### Variables requeridas en Railway
```
DATABASE_URL          # Railway lo provee automáticamente
REDIS_URL             # Railway lo provee automáticamente. Obligatorio: sin Redis la API no arranca
SECRET_KEY            # generar con: openssl rand -hex 32
CLOUDINARY_URL        # desde dashboard de Cloudinary
RESEND_API_KEY        # desde dashboard de Resend, con permiso "Sending access"
EMAIL_FROM            # PropiedadesRD <hola@tudominio.com>; el dominio debe estar verificado en Resend
FRONTEND_URL          # https://propiedades-rd.vercel.app, para los enlaces de los correos
ENVIRONMENT           # production
DEBUG                 # no definir, o false
FRONTEND_SECRET       # la misma clave en Railway y Vercel; generar con: openssl rand -hex 32
ALLOWED_ORIGINS       # https://propiedades-rd.vercel.app
```

Con `ENVIRONMENT=production` la API **no arranca** si `DEBUG` está encendido, si falta
`FRONTEND_SECRET`, si `FRONTEND_URL` no es https, si Redis no responde o si usa una clave que se publicó en GitHub.
El motivo aparece en los logs.

### Primer administrador
Registrar una cuenta aparte en el sitio (sin propiedades) y correr:
```bash
railway run python -m src.jobs.make_admin correo@ejemplo.com
```

### Alertas por correo
Crear en Railway otro servicio con el mismo repo y las mismas variables:
- **Start command:** `python -m src.jobs.send_alerts`
- **Cron schedule:** `0 12 * * *` (8:00 a. m. en RD; Railway usa UTC)

Manda un correo por persona con lo publicado desde el aviso anterior. Correrlo dos veces
no repite avisos. Si se agota el cupo de Resend se detiene, y el resto sale al día siguiente.

### Deploy continuo
Push a `main` → Railway hace deploy automático.

```bash
# Ver logs
railway logs

# Correr migraciones en prod
railway run alembic upgrade head
```

## Rollback

```bash
railway deployments
railway rollback
```

## Verificación post-deploy

```bash
curl https://api.propiedades-rd.railway.app/health
```
