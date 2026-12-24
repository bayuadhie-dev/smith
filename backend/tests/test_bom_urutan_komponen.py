"""BOM components are always read by line number.

PostgreSQL returns rows without ORDER BY in storage order, so a component whose price was updated moved to the
bottom of the list. SQLite happens to sort them through an index, hence the check on the query itself.
"""


def test_komponen_bom_dibaca_menurut_nomor_baris(db_session):
    from models.production import BillOfMaterials
    urut = [str(c) for c in BillOfMaterials.items.property.order_by]
    assert urut == ['bom_items.line_number', 'bom_items.id']
