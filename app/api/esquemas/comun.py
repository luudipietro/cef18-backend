from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, PlainSerializer

# Montos: Decimal internamente, número en el JSON.
Dinero = Annotated[Decimal, PlainSerializer(lambda v: float(v), return_type=float, when_used="json")]


class Esquema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
