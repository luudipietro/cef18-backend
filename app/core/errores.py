class ReglaNegocioError(Exception):
    """Violación de una regla de negocio del Modelo. El Controlador la traduce a HTTP 409/422."""

    def __init__(self, mensaje: str, codigo: int = 422):
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.codigo = codigo


class NoEncontradoError(ReglaNegocioError):
    def __init__(self, mensaje: str):
        super().__init__(mensaje, 404)
