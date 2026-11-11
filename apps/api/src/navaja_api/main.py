"""Aplicación FastAPI de Navaja."""

from fastapi import FastAPI

# Sin documentación automática: sus páginas cargan recursos de terceros.
app = FastAPI(title="Navaja API", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/api/salud")
def salud() -> dict[str, str]:
    """Indica que el servidor está en marcha."""
    return {"estado": "ok"}
