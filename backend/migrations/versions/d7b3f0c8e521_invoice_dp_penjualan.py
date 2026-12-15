"""invoice uang muka (DP) penjualan dan pemakaiannya di faktur

Revision ID: d7b3f0c8e521
Revises: c5e1a9d3b742
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = 'd7b3f0c8e521'
down_revision = 'c5e1a9d3b742'
branch_labels = None
depends_on = None

# Akun uang muka menurut mata uang (jawaban Finance, 2026-12-15). Hanya rangkaian
# 2101xx yang punya IDR, USD, dan CNY sekaligus. Bisa diganti di Preferensi Akun.
AKUN = (('akun_uang_muka_pelanggan_id', '210102', 'Uang Muka Penjualan IDR'),
        ('akun_uang_muka_pelanggan_usd_id', '210106', 'Uang Muka Penjualan USD'),
        ('akun_uang_muka_pelanggan_cny_id', '210104', 'Uang Muka Penjualan CNY'))


def upgrade():
    op.add_column('invoices', sa.Column('is_down_payment', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('invoices', sa.Column('down_payment_amount', sa.Numeric(15, 2), nullable=False, server_default='0'))
    op.create_table(
        'invoice_down_payment_usages',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('dp_invoice_id', sa.Integer(), sa.ForeignKey('invoices.id'), nullable=False, index=True),
        sa.Column('invoice_id', sa.Integer(), sa.ForeignKey('invoices.id'), nullable=False, index=True),
        sa.Column('amount', sa.Numeric(15, 2), nullable=False),
        sa.Column('tax_amount', sa.Numeric(15, 2), nullable=False, server_default='0'),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    for kolom in ('akun_uang_muka_pelanggan_usd_id', 'akun_uang_muka_pelanggan_cny_id'):
        op.add_column('sales_account_settings', sa.Column(kolom, sa.Integer(), sa.ForeignKey('accounts.id'), nullable=True))

    sambung = op.get_bind()
    baris = sambung.execute(sa.text('select id from sales_account_settings order by id limit 1')).scalar()
    if baris is None:
        sambung.execute(sa.text('insert into sales_account_settings (created_at, updated_at) values (now(), now())'))
        baris = sambung.execute(sa.text('select id from sales_account_settings order by id limit 1')).scalar()
    for kolom, kode, nama in AKUN:
        # Kode DAN nama dicocokkan: bagan akun tiap server bisa berbeda.
        akun = sambung.execute(sa.text(
            'select id from accounts where account_code = :k and account_name = :n '
            'and is_active and not is_header'), {'k': kode, 'n': nama}).scalar()
        if akun:
            sambung.execute(sa.text(
                f'update sales_account_settings set {kolom} = :a where id = :i and {kolom} is null'),
                {'a': akun, 'i': baris})


def downgrade():
    op.drop_column('sales_account_settings', 'akun_uang_muka_pelanggan_cny_id')
    op.drop_column('sales_account_settings', 'akun_uang_muka_pelanggan_usd_id')
    op.drop_table('invoice_down_payment_usages')
    op.drop_column('invoices', 'down_payment_amount')
    op.drop_column('invoices', 'is_down_payment')
