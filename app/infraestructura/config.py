from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración leída de variables de entorno / archivo .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://cef18:cef18_dev@localhost:5433/cef18"
    test_database_url: str = "postgresql+psycopg://cef18:cef18_dev@localhost:5433/cef18_test"
    jwt_secret: str = "cambiar-esta-clave-en-produccion"
    jwt_algoritmo: str = "HS256"
    jwt_expira_minutos: int = 480
    cors_origins: str = "http://localhost:5173"
    # RN-11 (confirmada por el club): no cobrar la cuota sin el seguro pagado (basta la 1ª cuota).
    seguro_antes_que_cuota: bool = True
    # RN-20: las cuotas sociales se cobran en orden (no se cobra noviembre con octubre sin pagar ni anular).
    cuotas_en_orden: bool = True
    # Caja diaria: para cobrar en efectivo o cargar un egreso de hoy, la caja de hoy tiene que estar abierta.
    caja_exige_apertura: bool = True

    seed_admin_password: str = "Admin.cef18"
    seed_secretario_password: str = "Secre.cef18"
    seed_encargado_password: str = "Pagos.cef18"

    @property
    def cors_lista(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
