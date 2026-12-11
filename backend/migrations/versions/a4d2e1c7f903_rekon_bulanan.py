"""Rekonsiliasi bank per bulan: tanda "sudah rekon" di mutasinya sendiri

Rekonsiliasi yang ada sekarang bekerja terbalik dari cara orang keuangan
mengerjakannya: rekening koran diimpor sebagai baris-baris, lalu tiap baris
dicocokkan ke jurnal. Tanda "sudah direkon" pun menempel di baris rekening
korannya, bukan di mutasi buku kita - jadi membuka Buku Besar satu rekening
tidak pernah bisa menjawab "baris mana yang sudah dicocokkan".

Yang diminta pemilik (2026-12-11): buka daftar mutasi kas/bank, pilih BULAN
(bukan rentang tanggal), centang baris yang sudah cocok dengan rekening koran,
dan unggah rekening korannya satu berkas per bank per bulan.

Kolom di sini yang membuat itu mungkin:
- `accounting_entries.reconciled` + siapa/kapan + rekening koran mana
- `bank_statements.file_path` - berkasnya benar-benar disimpan. Selama ini
  rekening koran dibaca lalu dibuang, hanya namanya yang tersisa, jadi tidak
  ada yang bisa membukanya lagi saat ditanya auditor.

Revision ID: a4d2e1c7f903
Revises: f1c4b8e26a37
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = 'a4d2e1c7f903'
down_revision = 'f1c4b8e26a37'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('accounting_entries',
                  sa.Column('reconciled', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('accounting_entries', sa.Column('reconciled_at', sa.DateTime(), nullable=True))
    op.add_column('accounting_entries', sa.Column('reconciled_by', sa.Integer(), nullable=True))
    op.add_column('accounting_entries',
                  sa.Column('bank_statement_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_entries_reconciled_by', 'accounting_entries', 'users',
                          ['reconciled_by'], ['id'])
    op.create_foreign_key('fk_entries_bank_statement', 'accounting_entries', 'bank_statements',
                          ['bank_statement_id'], ['id'])
    op.create_index('ix_accounting_entries_reconciled', 'accounting_entries', ['reconciled'])

    op.add_column('bank_statements', sa.Column('file_path', sa.String(length=500), nullable=True))
    op.add_column('bank_statements', sa.Column('file_size', sa.Integer(), nullable=True))
    op.add_column('bank_statements', sa.Column('notes', sa.Text(), nullable=True))


def downgrade():
    op.drop_column('bank_statements', 'notes')
    op.drop_column('bank_statements', 'file_size')
    op.drop_column('bank_statements', 'file_path')
    op.drop_index('ix_accounting_entries_reconciled', table_name='accounting_entries')
    op.drop_constraint('fk_entries_bank_statement', 'accounting_entries', type_='foreignkey')
    op.drop_constraint('fk_entries_reconciled_by', 'accounting_entries', type_='foreignkey')
    op.drop_column('accounting_entries', 'bank_statement_id')
    op.drop_column('accounting_entries', 'reconciled_by')
    op.drop_column('accounting_entries', 'reconciled_at')
    op.drop_column('accounting_entries', 'reconciled')
