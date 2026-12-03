"""anulacion de cobros y cuota vigente unica

- COBRO: estado (VIGENTE / ANULADO), motivo, fecha y usuario de la anulación.
- CARGO: la unicidad (socio, producto, período) pasa a aplicar solo a cargos no anulados, para poder
  volver a generar la cuota de un período cuya cuota fue anulada.

Revision ID: a534df789fcd
Revises: e85d9bacbdb8
Create Date: 2026-12-03 13:43:46.729544

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a534df789fcd'
down_revision: Union[str, Sequence[str], None] = 'e85d9bacbdb8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

estado_cobro = sa.Enum("VIGENTE", "ANULADO", name="estado_cobro")


def upgrade() -> None:
    estado_cobro.create(op.get_bind(), checkfirst=True)
    op.add_column("cobro", sa.Column("estado", estado_cobro, nullable=False, server_default="VIGENTE"))
    op.add_column("cobro", sa.Column("motivo_anulacion", sa.String(length=200), nullable=True))
    op.add_column("cobro", sa.Column("fecha_anulacion", sa.DateTime(timezone=True), nullable=True))
    op.add_column("cobro", sa.Column("anulado_por", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_cobro_anulado_por", "cobro", "usuario", ["anulado_por"], ["id"])

    op.drop_constraint("uq_cargo_periodo", "cargo", type_="unique")
    op.create_index("uq_cuota_vigente", "cargo", ["socio_id", "producto_id", "periodo"], unique=True,
                    postgresql_where=sa.text("estado <> 'ANULADO'"))


def downgrade() -> None:
    op.drop_index("uq_cuota_vigente", table_name="cargo")
    op.create_unique_constraint("uq_cargo_periodo", "cargo", ["socio_id", "producto_id", "periodo"])

    op.drop_constraint("fk_cobro_anulado_por", "cobro", type_="foreignkey")
    op.drop_column("cobro", "anulado_por")
    op.drop_column("cobro", "fecha_anulacion")
    op.drop_column("cobro", "motivo_anulacion")
    op.drop_column("cobro", "estado")
    estado_cobro.drop(op.get_bind(), checkfirst=True)
