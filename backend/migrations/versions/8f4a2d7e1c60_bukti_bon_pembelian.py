"""Lampiran bukti untuk bon pembelian

Bukti bahwa belanjanya benar-benar terjadi: foto nota toko, PDF/tangkapan
layar invoice untuk yang dibayar sendiri, atau tautan pesanan untuk belanja
online. Finance tidak bisa menjurnalkan bon sebelum buktinya ada.

Revision ID: 8f4a2d7e1c60
Revises: 7c3e10b4f9d2
Create Date: 2026-12-08
"""
import sqlalchemy as sa
from alembic import op

revision = '8f4a2d7e1c60'
down_revision = '7c3e10b4f9d2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'purchase_voucher_attachments',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('voucher_id', sa.Integer(),
                  sa.ForeignKey('purchase_vouchers.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('file_path', sa.String(length=500), nullable=True),
        sa.Column('file_name', sa.String(length=255), nullable=True),
        sa.Column('file_type', sa.String(length=100), nullable=True),
        sa.Column('file_size', sa.Integer(), nullable=True),
        sa.Column('url', sa.Text(), nullable=True),
        sa.Column('notes', sa.String(length=255), nullable=True),
        sa.Column('uploaded_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False,
                  server_default=sa.text('CURRENT_TIMESTAMP')),
    )
    op.create_index('ix_purchase_voucher_attachments_voucher_id',
                    'purchase_voucher_attachments', ['voucher_id'])


def downgrade():
    op.drop_index('ix_purchase_voucher_attachments_voucher_id',
                  table_name='purchase_voucher_attachments')
    op.drop_table('purchase_voucher_attachments')
