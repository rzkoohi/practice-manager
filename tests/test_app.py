"""Acceptance tests for the practice management application.

Uses synthetic data only — never real patient information.
Run with:  python -m unittest discover -s tests -v
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from backend import main as app_module
from backend.db import Database, payment_status
from backend import jalali
from backend.security import hash_password, verify_password


class JalaliTests(unittest.TestCase):
    def test_known_conversions(self):
        # 2024-03-20 = 1403-01-01 (Nowruz)
        self.assertEqual(jalali.to_jalaali(2024, 3, 20),
                         {'jy': 1403, 'jm': 1, 'jd': 1})
        # 2025-03-21 = 1404-01-01
        self.assertEqual(jalali.to_jalaali(2025, 3, 21),
                         {'jy': 1404, 'jm': 1, 'jd': 1})
        # round trip
        for iso in ('2020-01-01', '2024-02-29', '2026-12-13', '1999-07-15'):
            y, m, d = (int(x) for x in iso.split('-'))
            j = jalali.to_jalaali(y, m, d)
            back = jalali.to_gregorian(j['jy'], j['jm'], j['jd'])
            self.assertEqual(back.isoformat(), iso)

    def test_leap_years(self):
        self.assertTrue(jalali.is_leap_jalaali_year(1399))   # 2020-21 leap
        self.assertTrue(jalali.is_leap_jalaali_year(1403))   # 2024-25 leap
        self.assertFalse(jalali.is_leap_jalaali_year(1404))
        self.assertEqual(jalali.jalaali_month_length(1403, 12), 30)
        self.assertEqual(jalali.jalaali_month_length(1404, 12), 29)

    def test_month_boundaries(self):
        # end of Esfand 1402 (non-leap) -> 2024-03-19, day before Nowruz 1403
        self.assertEqual(jalali.to_gregorian(1402, 12, 29).isoformat(), '2024-03-19')
        # end of Esfand 1403 (leap) -> 2025-03-20
        self.assertEqual(jalali.to_gregorian(1403, 12, 30).isoformat(), '2025-03-20')

    def test_formatting(self):
        self.assertEqual(jalali.format_jalaali('2024-03-20'), '1403/01/01')
        self.assertIn('فروردین', jalali.format_jalaali('2024-03-20', with_month_name=True))
        self.assertTrue(jalali.format_jalaali('2024-03-20', persian_digits=True).startswith('۱۴۰۳'))


class SecurityTests(unittest.TestCase):
    def test_hash_and_verify(self):
        h = hash_password('s3cret/phrase')
        self.assertNotIn('s3cret', h)
        self.assertTrue(verify_password('s3cret/phrase', h))
        self.assertFalse(verify_password('wrong', h))
        self.assertFalse(verify_password('s3cret/phrase', 'garbage'))


class PaymentCalcTests(unittest.TestCase):
    def test_payment_status(self):
        self.assertEqual(payment_status(100, 0), 'unpaid')
        self.assertEqual(payment_status(100, 40), 'partial')
        self.assertEqual(payment_status(100, 100), 'paid')
        self.assertEqual(payment_status(0, 0), 'paid')


class ApiTests(unittest.TestCase):
    """End-to-end API tests against a temporary database."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, 'test.db')
        app_module.create_app(self.db_path)
        self.client = TestClient(app_module.app)
        r = self.client.post('/api/login',
                             json={'username': 'admin', 'password': 'abcd/1234'})
        assert r.status_code == 200, r.text
        # Auth is the session cookie only (set automatically by the
        # client); the old CSRF header is no longer used server-side.

    def tearDown(self):
        # Close the sqlite connection first, then remove the tree.
        try:
            app_module.db._conn.close()
        except Exception:
            pass
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers ---------------------------------------------------------
    def add_patient(self, name='Test Person One', price=500000, **extra):
        r = self.client.post('/api/patients', json=({
            'full_name': name, 'session_price': price,
            'weekly_day': 0, 'weekly_time': '10:00',
            'session_duration': 50, 'notes': 'synthetic test data',
        } | extra))
        assert r.status_code == 200, r.text
        return r.json()['id']

    # -- auth ------------------------------------------------------------
    def test_login_required(self):
        c = TestClient(app_module.app)
        self.assertEqual(c.get('/api/patients').status_code, 401)

    def test_write_requires_login(self):
        # The CSRF double-submit was removed (localhost-only app, JSON-only
        # writes); authentication is now solely the session cookie.
        c = TestClient(app_module.app)
        r = c.post('/api/patients', json={'full_name': 'X'})
        self.assertEqual(r.status_code, 401)

    def test_password_change(self):
        r = self.client.post('/api/change-password', json={
            'current_password': 'abcd/1234', 'new_password': 'newpass/99'})
        self.assertEqual(r.status_code, 200)
        c2 = TestClient(app_module.app)
        self.assertEqual(c2.post('/api/login', json={
            'username': 'admin', 'password': 'newpass/99'}).status_code, 200)

    # -- patients ----------------------------------------------------------
    def test_patient_crud_and_archive(self):
        pid = self.add_patient('Archive Me')
        r = self.client.patch('/api/patients/%d' % pid,
                              json={'full_name': 'Archive Me Edited', 'session_price': 700000})
        self.assertEqual(r.status_code, 200)
        p = self.client.get('/api/patients/%d' % pid).json()
        self.assertEqual(p['full_name'], 'Archive Me Edited')
        # archive keeps history
        self.client.post('/api/sessions', json={
            'patient_id': pid, 'session_date': '2026-01-05', 'start_time': '10:00',
            'status': 'completed', 'notes': 'kept'})
        self.client.post('/api/patients/%d/archive' % pid)
        active = self.client.get('/api/patients').json()
        self.assertNotIn(pid, [x['id'] for x in active])
        archived = self.client.get('/api/patients?archived=true').json()
        self.assertIn(pid, [x['id'] for x in archived])
        # restore
        self.client.post('/api/patients/%d/archive?archived=false' % pid)
        p = self.client.get('/api/patients/%d' % pid).json()
        self.assertEqual(len(p['sessions']), 1)
        self.assertEqual(p['sessions'][0]['notes'], 'kept')

    def test_search_and_tag_filter(self):
        self.add_patient('Searchable Alpha')
        self.add_patient('Other Beta')
        tag = self.client.post('/api/tags', json={'name': 'synthetic-tag', 'color': '#123456'}).json()['id']
        pid = self.client.get('/api/patients?search=Alpha').json()[0]['id']
        self.client.patch('/api/patients/%d' % pid, json={'tags': [tag]})
        found = self.client.get('/api/patients?tag_id=%d' % tag).json()
        self.assertEqual([x['id'] for x in found], [pid])
        # deleting a tag keeps the patient
        self.client.delete('/api/tags/%d' % tag)
        self.assertEqual(len(self.client.get('/api/patients').json()), 2)

    # -- sessions & payments -------------------------------------------------
    def test_session_notes_persist_and_edit(self):
        pid = self.add_patient()
        sid = self.client.post('/api/sessions', json={
            'patient_id': pid, 'session_date': '2026-01-05', 'start_time': '10:00',
            'status': 'scheduled', 'notes': 'first draft'}).json()['id']
        self.client.patch('/api/sessions/%d' % sid,
                          json={'notes': 'final notes', 'status': 'completed'})
        s = self.client.get('/api/sessions/%d' % sid).json()
        self.assertEqual(s['notes'], 'final notes')
        self.assertEqual(s['status'], 'completed')

    def test_price_snapshot_and_paid_flag(self):
        pid = self.add_patient(price=500000)
        sid = self.client.post('/api/sessions', json={
            'patient_id': pid, 'session_date': '2026-01-05', 'start_time': '10:00',
            'status': 'completed'}).json()['id']
        s = self.client.get('/api/sessions/%d' % sid).json()
        self.assertEqual(s['amount_charged'], 500000)  # snapshot at creation
        self.assertFalse(s['is_paid'])
        # change patient price afterwards — must not affect the session
        self.client.patch('/api/patients/%d' % pid, json={'session_price': 900000})
        s = self.client.get('/api/sessions/%d' % sid).json()
        self.assertEqual(s['amount_charged'], 500000)
        # mark as paid
        self.client.patch('/api/sessions/%d' % sid, json={'is_paid': True})
        s = self.client.get('/api/sessions/%d' % sid).json()
        self.assertTrue(s['is_paid'])
        # unpaid again
        self.client.patch('/api/sessions/%d' % sid, json={'is_paid': False})
        s = self.client.get('/api/sessions/%d' % sid).json()
        self.assertFalse(s['is_paid'])

    def test_partner_notes(self):
        pid = self.add_patient()
        sid = self.client.post('/api/sessions', json={
            'patient_id': pid, 'session_date': '2026-01-05', 'start_time': '10:00',
            'notes': 'therapist note', 'partner_notes': 'wife note'}).json()['id']
        s = self.client.get('/api/sessions/%d' % sid).json()
        self.assertEqual(s['notes'], 'therapist note')
        self.assertEqual(s['partner_notes'], 'wife note')
        self.client.patch('/api/sessions/%d' % sid,
                          json={'partner_notes': 'updated wife note'})
        s = self.client.get('/api/sessions/%d' % sid).json()
        self.assertEqual(s['partner_notes'], 'updated wife note')
        self.assertEqual(s['notes'], 'therapist note')  # untouched

    # -- recurring appointments ------------------------------------------------
    def test_recurring_expansion_and_exceptions(self):
        pid = self.add_patient()
        # Day numbering: Saturday=0, Sunday=1, Monday=2, … Friday=6.
        # Appointment every Monday (2) from 2026-01-05 (a Monday).
        aid = self.client.post('/api/appointments', json={
            'patient_id': pid, 'day_of_week': 2, 'start_time': '10:00',
            'duration': 50, 'active_from': '2026-01-05'}).json()['id']
        occ = self.client.get('/api/calendar?from_date=2026-01-05&to_date=2026-01-25').json()
        dates = [o['date'] for o in occ['appointments'] if o['patient_id'] == pid]
        self.assertEqual(dates, ['2026-01-05', '2026-01-12', '2026-01-19'])
        # cancel one occurrence
        self.client.post('/api/appointments/%d/exceptions' % aid, json={
            'exception_date': '2026-01-12', 'action': 'cancelled'})
        occ = self.client.get('/api/calendar?from_date=2026-01-05&to_date=2026-01-25').json()
        dates = [o['date'] for o in occ['appointments'] if o['patient_id'] == pid]
        self.assertEqual(dates, ['2026-01-05', '2026-01-19'])
        # reschedule one occurrence
        self.client.post('/api/appointments/%d/exceptions' % aid, json={
            'exception_date': '2026-01-19', 'action': 'rescheduled',
            'new_date': '2026-01-21', 'new_time': '14:00'})
        occ = self.client.get('/api/calendar?from_date=2026-01-05&to_date=2026-01-25').json()
        mine = [o for o in occ['appointments'] if o['patient_id'] == pid]
        self.assertEqual([(o['date'], o['start_time']) for o in mine],
                         [('2026-01-05', '10:00'), ('2026-01-21', '14:00')])

    def test_recurring_does_not_create_sessions(self):
        pid = self.add_patient()
        self.client.post('/api/appointments', json={
            'patient_id': pid, 'day_of_week': 2, 'start_time': '10:00',
            'active_from': '2026-01-05'})
        sessions = self.client.get('/api/sessions').json()
        self.assertEqual(sessions, [])

    def test_day_numbering_saturday_first(self):
        """Saturday=0 … Friday=6; a Monday appointment must land on Mondays."""
        db = app_module.db
        pid = self.add_patient()
        db.create_appointment({'patient_id': pid, 'day_of_week': 2,  # Monday
                               'start_time': '10:00', 'active_from': '2026-01-05'})
        occ = db.appointment_occurrences('2026-01-05', '2026-01-11')
        self.assertEqual([o['date'] for o in occ], ['2026-01-05'])  # Monday only
        db.create_appointment({'patient_id': pid, 'day_of_week': 0,  # Saturday
                               'start_time': '09:00', 'active_from': '2026-01-03'})
        occ = db.appointment_occurrences('2026-01-03', '2026-01-09')  # Sat Jan 3 … Fri Jan 9
        # Monday (Jan 5) and Saturday (Jan 3) both fall in range
        self.assertEqual([o['date'] for o in occ], ['2026-01-03', '2026-01-05'])

    def test_duplicate_detection(self):
        db = app_module.db
        pid = self.add_patient()
        sid = db.create_session({'patient_id': pid, 'session_date': '2026-01-05',
                                 'start_time': '10:00', 'status': 'scheduled'})
        self.assertEqual(db.check_duplicate(pid, '2026-01-05', '10:00'), sid)
        self.assertIsNone(db.check_duplicate(pid, '2026-01-05', '11:00'))

    # -- custom fields ---------------------------------------------------------
    def test_custom_field_lifecycle(self):
        fid = self.client.post('/api/custom-fields', json={
            'entity': 'patient', 'label': 'Referrer', 'field_type': 'short_text'}).json()['id']
        pid = self.add_patient(custom_fields={str(fid): 'Clinic X'})
        p = self.client.get('/api/patients/%d' % pid).json()
        self.assertEqual(p['custom_values'][str(fid)], 'Clinic X')
        # type change between structured types is rejected once values exist
        fid2 = self.client.post('/api/custom-fields', json={
            'entity': 'patient', 'label': 'Score', 'field_type': 'number'}).json()['id']
        pid2 = self.add_patient('Type Change Two', custom_fields={str(fid2): '42'})
        r = self.client.patch('/api/custom-fields/%d' % fid2,
                              json={'field_type': 'dropdown'})
        self.assertEqual(r.status_code, 400)
        # archive mode keeps values but hides the field
        self.client.delete('/api/custom-fields/%d?mode=archive' % fid)
        visible = self.client.get('/api/custom-fields?entity=patient').json()
        self.assertNotIn(fid, [f['id'] for f in visible])
        p = self.client.get('/api/patients/%d' % pid).json()
        self.assertEqual(p['custom_values'][str(fid)], 'Clinic X')
        # purge mode removes values explicitly
        self.client.delete('/api/custom-fields/%d?mode=purge' % fid)
        p = self.client.get('/api/patients/%d' % pid).json()
        self.assertNotIn(str(fid), p['custom_values'])

    # -- personal events ---------------------------------------------------------
    def test_personal_event_weekly_repeat(self):
        # 2026-01-07 is a Wednesday; repeats Wednesdays.
        eid = self.client.post('/api/personal-events', json={
            'title': 'Supervision', 'event_date': '2026-01-07', 'start_time': '09:00',
            'category': 'personal_meeting', 'repeat_weekly': True,
            'repeat_until': '2026-01-28'}).json()['id']
        occ = self.client.get('/api/calendar?from_date=2026-01-05&to_date=2026-01-25').json()
        titles = [e['title'] for e in occ['personal']]
        self.assertEqual(titles.count('Supervision'), 3)  # Jan 7, 14, 21
        self.client.delete('/api/personal-events/%d' % eid)
        occ = self.client.get('/api/calendar?from_date=2026-01-05&to_date=2026-01-25').json()
        self.assertEqual(occ['personal'], [])

    # -- settings & persistence ---------------------------------------------------
    def test_settings_and_language(self):
        r = self.client.put('/api/settings', json={'key': 'language', 'value': 'fa'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get('/api/settings').json()['language'], 'fa')

    def test_data_persists_across_restart(self):
        pid = self.add_patient('Persistent Person')
        # simulate restart: new Database on the same file
        db2 = Database(self.db_path)
        p = db2.get_patient(pid)
        self.assertEqual(p['full_name'], 'Persistent Person')
        self.assertEqual(db2.get_setting('language'), 'en')

    def test_dashboard_summary(self):
        pid = self.add_patient()
        self.client.post('/api/sessions', json={
            'patient_id': pid, 'session_date': '2026-01-05', 'start_time': '10:00',
            'status': 'completed', 'amount_charged': 100, 'is_paid': False})
        self.client.post('/api/sessions', json={
            'patient_id': pid, 'session_date': '2026-01-06', 'start_time': '10:00',
            'status': 'completed', 'amount_charged': 200, 'is_paid': True})
        d = self.client.get('/api/dashboard').json()
        self.assertEqual(d['active_patients'], 1)
        self.assertEqual(d['pending_payments'], 100)  # only the unpaid session


if __name__ == '__main__':
    unittest.main(verbosity=2)
