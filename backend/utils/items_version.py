"""One short value that changes whenever a product or material is added, edited or deleted."""
from sqlalchemy import func

from models import Material, Product, db


def items_version():
    parts = []
    for model in (Product, Material):
        count, last_id, changed = db.session.query(func.count(model.id), func.max(model.id), func.max(model.updated_at)).one()
        parts.append(f'{count}.{last_id or 0}.{changed.timestamp() if changed else 0}')
    return '-'.join(parts)
