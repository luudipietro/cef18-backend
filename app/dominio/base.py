"""Base declarativa de las entidades del dominio."""
from sqlalchemy import Numeric
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


Dinero = Numeric(12, 2)
