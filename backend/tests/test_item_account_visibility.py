"""Item screens: roles without finance access see account names but cannot change them."""
import pytest

from models import db
from tests.test_izin_master_barang import _login, _user_peran


@pytest.fixture
def accounts(db_session):
    from models.finance import Account
    stock = Account(account_code='NM-1', account_name='Persediaan Uji', account_type='asset', normal_balance='debit', is_active=True)
    other = Account(account_code='NM-2', account_name='Persediaan Lain', account_type='asset', normal_balance='debit', is_active=True)
    bank = Account(account_code='NM-3', account_name='Bank Uji', account_type='asset', normal_balance='debit', is_active=True, is_cash_bank=True)
    db_session.add_all([stock, other, bank])
    db_session.commit()
    return stock.id, other.id, bank.id


def test_names_without_balance_or_bank_accounts(client, app, db_session, accounts):
    _user_peran(app, db_session, 'orangrnd', ['products.view'])
    h = _login(client, 'orangrnd')
    r = client.get('/api/finance/accounts/names', headers=h)
    assert r.status_code == 200
    rows = {a['code']: a for a in r.get_json()['accounts']}
    assert rows['NM-1']['name'] == 'Persediaan Uji'
    assert 'balance' not in rows['NM-1'] and 'NM-3' not in rows
    assert client.get('/api/finance/accounts', headers=h).status_code == 403


def test_finance_sees_bank_and_outsider_sees_nothing(client, app, db_session, accounts):
    _user_peran(app, db_session, 'orangfin', ['finance.view'])
    _user_peran(app, db_session, 'oranglain', ['dashboard.view'])
    rows = client.get('/api/finance/accounts/names', headers=_login(client, 'orangfin')).get_json()['accounts']
    assert 'NM-3' in {a['code'] for a in rows}
    assert client.get('/api/finance/accounts/names', headers=_login(client, 'oranglain')).status_code == 403


@pytest.mark.parametrize('kind', ['products', 'materials'])
def test_only_finance_changes_item_accounts(client, app, db_session, accounts, test_product, test_material, kind):
    item = test_product if kind == 'products' else test_material
    model, item_id = type(item), item.id
    stock, other, _ = accounts
    item.akun_persediaan_id = stock
    db_session.commit()
    _user_peran(app, db_session, 'orangrnd', [f'{kind}.view', f'{kind}.edit'])
    _user_peran(app, db_session, 'orangfin', [f'{kind}.view', f'{kind}.edit', 'finance.view'])
    h, url = _login(client, 'orangrnd'), f'/api/{kind}/{item_id}'

    def held():
        db.session.expire_all()
        row = db.session.get(model, item_id)
        return row.akun_persediaan_id, row.lead_time_days

    r = client.put(url, headers=h, json={'lead_time_days': 9, 'akun_persediaan_id': stock, 'akun_hpp_id': None})
    assert r.status_code == 200, r.get_json()
    assert held() == (stock, 9)
    for value in (other, None):
        assert client.put(url, headers=h, json={'lead_time_days': 3, 'akun_persediaan_id': value}).status_code == 403
        assert held() == (stock, 9)
    r = client.put(url, headers=_login(client, 'orangfin'), json={'akun_persediaan_id': other})
    assert r.status_code == 200, r.get_json()
    assert held()[0] == other
