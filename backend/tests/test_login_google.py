"""Login Google tidak boleh membuat akun baru (2026-12-18)."""
from unittest.mock import MagicMock, patch


def _google(email):
    token = MagicMock(status_code=200)
    token.json.return_value = {'access_token': 'x'}
    info = MagicMock(status_code=200)
    info.json.return_value = {'email': email, 'name': 'Orang Asing', 'id': 'g-1'}
    return patch('requests.post', return_value=token), patch('requests.get', return_value=info)


def test_email_tak_dikenal_ditolak_tanpa_membuat_akun(app, client, db_session):
    from models.user import User
    app.config['GOOGLE_CLIENT_ID'], app.config['GOOGLE_CLIENT_SECRET'] = 'id', 'rahasia'
    jumlah = User.query.count()
    a, b = _google('orang.asing@gmail.com')
    with a, b:
        r = client.post('/api/auth/google/callback', json={'code': 'c'})
    assert r.status_code == 403 and 'belum terdaftar' in r.get_json()['error']
    assert User.query.count() == jumlah


def test_email_terdaftar_tetap_bisa_masuk(app, client, test_user):
    app.config['GOOGLE_CLIENT_ID'], app.config['GOOGLE_CLIENT_SECRET'] = 'id', 'rahasia'
    a, b = _google(test_user.email)
    with a, b:
        r = client.post('/api/auth/google/callback', json={'code': 'c'})
    assert r.status_code == 200 and r.get_json()['user']['username'] == test_user.username


def test_jalur_lama_tidak_membuat_akun_dan_tujuan_tidak_bisa_dibelokkan(app, db_session):
    from models.user import User
    from routes.oauth import get_or_create_user_from_google
    with app.test_request_context():
        assert get_or_create_user_from_google({'email': 'orang.asing@gmail.com', 'name': 'X'}) == (None, False)
    assert not User.query.filter_by(email='orang.asing@gmail.com').first()
    import inspect, routes.oauth as o
    assert "request.args.get('redirect_uri'" not in inspect.getsource(o)
