"""Punto de entrada de la API (capa Controlador del patrón MVC)."""
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.controladores import (auth, caja, cargos, catalogos, cobros, liquidaciones, montos, profesores,
                                   reportes, socios, usuarios)
from app.infraestructura.config import get_settings
from app.dominio.errores import ReglaNegocioError

_docs = get_settings().api_docs  # en producción, sin documentación pública de la API
app = FastAPI(title="CEF 18 · Sistema de Gestión",
              description="API de cobros, pago a profesores y caja diaria del Club Educador de Fútbol 18.",
              version="0.1.0", docs_url="/docs" if _docs else None, redoc_url="/redoc" if _docs else None,
              openapi_url="/openapi.json" if _docs else None)

app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_lista, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(ReglaNegocioError)
def regla_negocio(_: Request, exc: ReglaNegocioError):
    """Las violaciones de reglas del Modelo se informan con un mensaje legible para la Vista."""
    return JSONResponse(status_code=exc.codigo, content={"detail": exc.mensaje})


for r in (auth.router, socios.router, cargos.router, cobros.router, catalogos.router, usuarios.router,
          profesores.router, liquidaciones.router, montos.router, caja.router, reportes.router):
    app.include_router(r)


@app.get("/salud", tags=["Sistema"])
def salud():
    return {"estado": "ok"}
