/* Practice Manager — single-page application. */
(function () {
  'use strict';

  // ---------------------------------------------------------------- state
  const S = {
    lang: localStorage.getItem('pm_lang') || 'en',
    me: null,
    settings: {},
    tags: [],
    fieldDefs: { patient: [], session: [] },
    route: { page: 'dashboard', param: null },
    payFilter: 'all',
    calWeekStart: null,   // ISO date of Saturday (start of the Iranian week)
    calData: null,
  };
  // Week starts on Saturday (شنبه), the Iranian week order.
  const DAY_KEYS = ['saturday','sunday','monday','tuesday','wednesday','thursday','friday'];
  const FIELD_TYPE_KEYS = ['short_text','long_text','number','date','dropdown','checkbox','multiselect'];
  const SESSION_STATUSES = ['scheduled','completed','cancelled','no_show','rescheduled'];
  const PAYMENT_METHODS = ['cash','card','transfer','other'];
  const PERSONAL_CATS = ['personal_meeting','doctor_appointment','holiday','administrative','other'];
  const CAL_START_HOUR = 0, CAL_END_HOUR = 24, SLOT_H = 56;

  // ---------------------------------------------------------------- helpers
  const $ = (sel, el) => (el || document).querySelector(sel);
  function t(key) { return (I18N[S.lang] && I18N[S.lang][key]) || I18N.en[key] || key; }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g,
      c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }
  function isFa() { return S.lang === 'fa'; }
  function fmtDate(iso, opts) {
    if (!iso) return '—';
    opts = opts || {};
    // Guard against out-of-range or malformed dates (e.g. year 0009 from a
    // mistyped date input) so one bad record never breaks a whole page.
    if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return esc(iso);
    const [y, m, d] = iso.split('-').map(Number);
    if (y < 1000 || m < 1 || m > 12 || d < 1 || d > 31) return iso;
    if (isFa()) {
      try {
        return Jalali.formatJalaali(iso, { faDigits: true, monthName: opts.monthName });
      } catch (e) { return iso; }
    }
    if (opts.long) return t('months')[m - 1] + ' ' + d + ', ' + y;
    return iso.split('-').reverse().join('/');
  }
  // Display a time (HH:MM) with Persian digits when the language is فارسی.
  function fmtTime(hhmm) {
    if (!hhmm) return '';
    return isFa() ? Jalali.faDigits(String(hhmm)) : String(hhmm);
  }
  function fmtMoney(n) {
    n = Number(n || 0);
    const s = n.toLocaleString(isFa() ? 'fa-IR' : 'en-US');
    return s + (isFa() ? ' تومان' : ' Tomans');
  }
  function todayISO() {
    const d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') +
      '-' + String(d.getDate()).padStart(2, '0');
  }
  function addDays(iso, n) {
    const d = new Date(iso + 'T00:00:00');
    d.setDate(d.getDate() + n);
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') +
      '-' + String(d.getDate()).padStart(2, '0');
  }
  function weekStartOf(iso) {
    const d = new Date(iso + 'T00:00:00');
    const wd = (d.getDay() + 1) % 7;   // 0 = Saturday (شنبه)
    return addDays(iso, -wd);
  }
  // Day index in the Iranian week: Saturday=0 … Friday=6
  function weekdayOf(iso) { return (new Date(iso + 'T00:00:00').getDay() + 1) % 7; }
  function timeToMin(hhmm) { const [h, m] = hhmm.split(':').map(Number); return h * 60 + m; }
  function minToTime(min) {
    return String(Math.floor(min / 60)).padStart(2, '0') + ':' + String(min % 60).padStart(2, '0');
  }
  function dayName(idx) { return t(DAY_KEYS[idx]); }

  // ---------------------------------------------------------------- api
  // Auth is the signed, httponly session cookie (sent automatically).
  // The old CSRF header/cookie dance was removed — it caused persistent
  // stale-token 403s and added no security for a localhost-only app.
  async function api(path, opts) {
    opts = opts || {};
    const headers = Object.assign({}, opts.headers);
    let body;
    if (opts.raw) {
      // Raw binary body (e.g. audio upload) — no JSON wrapping.
      body = opts.body;
    } else {
      headers['Content-Type'] = 'application/json';
      body = opts.body ? JSON.stringify(opts.body) : undefined;
    }
    const res = await fetch('/api' + path, {
      method: opts.method || 'GET',
      headers,
      body,
      credentials: 'same-origin',
    });
    if (res.status === 401) { renderLogin(); throw new Error('unauthorized'); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      // detail is normally a string; never show '[object Object]'.
      let msg = data.detail;
      if (msg && typeof msg === 'object') {
        msg = Array.isArray(msg)
          ? msg.map(e => e.msg || e.detail || String(e)).join('; ')
          : (msg.msg || msg.detail || JSON.stringify(msg));
      }
      throw new Error(msg || 'Request failed');
    }
    return data;
  }

  // ---------------------------------------------------------------- toast
  function toast(msg, kind) {
    let root = $('#toast-root');
    if (!root) { root = document.createElement('div'); root.id = 'toast-root'; document.body.appendChild(root); }
    const el = document.createElement('div');
    el.className = 'toast ' + (kind || '');
    el.textContent = msg;
    root.appendChild(el);
    setTimeout(() => el.remove(), 3200);
  }

  // ---------------------------------------------------------------- modal
  function openModal(title, bodyHTML, footHTML) {
    closeModal();
    const ov = document.createElement('div');
    ov.className = 'modal-overlay';
    ov.id = 'modal-root';
    ov.innerHTML =
      '<div class="modal">' +
        '<div class="modal-head"><div class="modal-title">' + esc(title) + '</div>' +
        '<button class="modal-close" onclick="document.getElementById(\'modal-root\').remove()">&times;</button></div>' +
        '<div class="modal-body">' + bodyHTML + '</div>' +
        (footHTML ? '<div class="modal-foot">' + footHTML + '</div>' : '') +
      '</div>';
    ov.addEventListener('mousedown', e => { if (e.target === ov) ov.remove(); });
    document.body.appendChild(ov);
    return ov;
  }
  function closeModal() { const m = $('#modal-root'); if (m) m.remove(); }
  function confirmDialog(msg, onYes) {
    const ov = openModal(t('confirm'),
      '<p style="font-size:.92rem">' + esc(msg) + '</p>',
      '<button class="btn btn-ghost" id="cf-no">' + esc(t('cancel')) + '</button>' +
      '<button class="btn btn-danger" id="cf-yes">' + esc(t('confirm')) + '</button>');
    $('#cf-no', ov).onclick = () => ov.remove();
    $('#cf-yes', ov).onclick = () => { ov.remove(); onYes(); };
  }

  // ---------------------------------------------------------------- form helpers
  function fieldHTML(cfg) {
    // cfg: {id,label,type,value,options,required,full}
    const id = cfg.id;
    const full = cfg.full ? ' full' : '';
    let input = '';
    const v = cfg.value == null ? '' : cfg.value;
    const ph = cfg.placeholder ? ' placeholder="' + esc(cfg.placeholder) + '"' : '';
    switch (cfg.type) {
      case 'long_text':
        input = '<textarea id="' + id + '" rows="4">' + esc(v) + '</textarea>'; break;
      case 'number':
        input = '<input type="number" id="' + id + '"' + (cfg.attrs || '') + ' value="' + esc(v) + '">'; break;
      case 'date':
        input = '<input type="date" id="' + id + '" value="' + esc(v) + '">'; break;
      case 'time':
        input = '<input type="time" id="' + id + '" value="' + esc(v) + '">'; break;
      case 'select':
        input = '<select id="' + id + '">' + (cfg.options || []).map(o =>
          '<option value="' + esc(o.value) + '"' + (String(o.value) === String(v) ? ' selected' : '') + '>' +
          esc(o.label) + '</option>').join('') + '</select>'; break;
      case 'checkbox':
        return '<div class="check-row' + full + '"><input type="checkbox" id="' + id + '"' +
          (v ? ' checked' : '') + '><label for="' + id + '">' + esc(cfg.label) + '</label></div>';
      case 'multiselect': {
        const sel = Array.isArray(v) ? v.map(String) : [];
        input = '<select id="' + id + '" multiple size="' + Math.min(6, (cfg.options || []).length || 3) + '">' +
          (cfg.options || []).map(o =>
            '<option value="' + esc(o.value) + '"' + (sel.includes(String(o.value)) ? ' selected' : '') + '>' +
            esc(o.label) + '</option>').join('') + '</select>';
        break;
      }
      default:
        input = '<input type="' + (cfg.type === 'password' ? 'password' : 'text') + '"' +
          ' id="' + id + '" value="' + esc(v) + '"' + (cfg.attrs || '') + ph + '>';
    }
    return '<div class="form-field' + full + '"><label for="' + id + '">' + esc(cfg.label) +
      (cfg.required ? ' *' : '') + '</label>' + input + '</div>';
  }
  function formValues(ov, ids) {
    const out = {};
    for (const id of ids) {
      const el = $('#' + id, ov);
      if (!el) continue;
      if (el.type === 'checkbox') out[id] = el.checked;
      else if (el.multiple) out[id] = Array.from(el.selectedOptions).map(o => o.value);
      else out[id] = el.value;
    }
    return out;
  }
  function customFieldInputs(entity, values) {
    const defs = S.fieldDefs[entity].filter(f => !f.hidden);
    if (!defs.length) return '';
    return '<div class="divider"></div><div class="full" style="font-weight:600;font-size:.85rem;color:var(--text-2)">' +
      esc(t('custom_field')) + '</div>' +
      defs.map(f => {
        const val = (values || {})[String(f.id)] || '';
        const opts = f.field_type === 'dropdown' || f.field_type === 'multiselect'
          ? JSON.parse(f.options).map(o => ({ value: o, label: o })) : [];
        let type = f.field_type;
        if (f.field_type === 'short_text') type = 'text';
        return fieldHTML({ id: 'cf_' + f.id, label: f.label, type: type,
                           value: val, options: opts, full: f.field_type === 'long_text' || f.field_type === 'multiselect' });
      }).join('');
  }
  function collectCustomFields(entity, ov) {
    const out = {};
    for (const f of S.fieldDefs[entity].filter(x => !x.hidden)) {
      const el = $('#cf_' + f.id, ov);
      if (!el) continue;
      out[String(f.id)] = el.multiple
        ? el.selectedOptions[0] ? Array.from(el.selectedOptions).map(o => o.value).join(',') : ''
        : (el.type === 'checkbox' ? (el.checked ? '1' : '') : el.value);
    }
    return out;
  }

  // ---------------------------------------------------------------- shell
  function setLang(lang) {
    S.lang = lang;
    localStorage.setItem('pm_lang', lang);
    document.documentElement.dir = lang === 'fa' ? 'rtl' : 'ltr';
    document.documentElement.lang = lang;
  }


  function renderShell() {
    const nav = [
      ['dashboard', t('dashboard'), 'M3 12l9-9 9 9M5 10v10h5v-6h4v6h5V10'],
      ['patients', t('patients'), 'M16 21v-2a4 4 0 00-4-4H6a4 4 0 00-4 4v2M9 11a4 4 0 100-8 4 4 0 000 8zM22 21v-2a4 4 0 00-3-3.87M16 3.13a4 4 0 010 7.75'],
      ['calendar', t('calendar'), 'M8 2v4M16 2v4M3 8h18M5 4h14a2 2 0 012 2v14a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2z'],
      ['payments', t('payments'), 'M12 1v22M17 5H9.5a3.5 3.5 0 000 7h5a3.5 3.5 0 010 7H6'],
      ['chat', t('ai_chat'), 'M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z'],
      ['asr', t('asr_settings'), 'M12 1a3 3 0 00-3 3v8a3 3 0 006 0V4a3 3 0 00-3-3zM19 10v2a7 7 0 01-14 0v-2M12 19v4M8 23h8'],
      ['settings', t('settings'), 'M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 11-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 11-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 11-2.83-2.83l.06-.06a1.65 1.65 0 00.33-1.82 1.65 1.65 0 00-1.51-1H3a2 2 0 110-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 112.83-2.83l.06.06a1.65 1.65 0 001.82.33H9a1.65 1.65 0 001-1.51V3a2 2 0 114 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 112.83 2.83l-.06.06a1.65 1.65 0 00-.33 1.82V9a1.65 1.65 0 001.51 1H21a2 2 0 110 4h-.09a1.65 1.65 0 00-1.51 1z'],
    ];
    $('#app').innerHTML =
      '<aside class="sidebar">' +
        '<div class="logo"><span class="dot"></span>' + esc(t('app_name')) + '</div>' +
        nav.map(([page, label, path]) =>
          '<button class="nav-item' + (S.route.page === page ? ' active' : '') + '" data-page="' + page + '">' +
          '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="' + path + '"/></svg>' +
          esc(label) + '</button>').join('') +
        '<div class="sidebar-footer">' +
          '<button class="nav-item" id="lang-toggle">' + (isFa() ? 'English' : 'فارسی') + '</button>' +
          '<button class="nav-item" id="logout-btn">' + esc(t('logout')) + '</button>' +
        '</div>' +
      '</aside>' +
      '<main class="main" id="main"></main>';
    document.querySelectorAll('.nav-item[data-page]').forEach(b =>
      b.onclick = () => navigate(b.dataset.page));
    $('#lang-toggle').onclick = () => { setLang(isFa() ? 'en' : 'fa'); refreshAll(); };
    $('#logout-btn').onclick = async () => { await api('/logout', { method: 'POST' }); renderLogin(); };
  }

  async function refreshAll() {
    try {
      S.tags = await api('/tags');
      S.fieldDefs.patient = await api('/custom-fields?entity=patient');
      S.fieldDefs.session = await api('/custom-fields?entity=session');
      S.settings = await api('/settings');
      renderShell();
      await renderRoute();
    } catch (e) { /* login screen handles 401 */ }
  }

  function navigate(page, param) {
    S.route = { page, param: param || null };
    location.hash = '#' + page + (param ? '/' + param : '');
    renderShell();
    renderRoute();
  }

  async function renderRoute() {
    const main = $('#main');
    if (!main) return;
    if (window.__pmPageCleanup) { window.__pmPageCleanup(); window.__pmPageCleanup = null; }
    main.classList.remove('main-wide');
    main.innerHTML = '<div class="empty-note">…</div>';
    try {
      if (S.route.page === 'patients') await renderPatients(main);
      else if (S.route.page === 'patient') await renderPatientProfile(main, S.route.param);
      else if (S.route.page === 'calendar') await renderCalendar(main);
      else if (S.route.page === 'payments') await renderPayments(main);
      else if (S.route.page === 'chat') await renderChat(main);
      else if (S.route.page === 'asr') await renderAsr(main);
      else if (S.route.page === 'settings') await renderSettings(main);
      else await renderDashboard(main);
    } catch (e) {
      main.innerHTML = '<div class="error-msg">' + esc(e.message) + '</div>';
    }
  }

  // ---------------------------------------------------------------- login
  function renderLogin() {
    setLang(S.lang);
    $('#app').innerHTML =
      '<div class="login-wrap" style="flex:1">' +
      '<form class="login-card" id="login-form">' +
        '<h1>' + esc(t('app_name')) + '</h1>' +
        '<div class="sub">' + esc(t('login')) + '</div>' +
        '<div id="login-error"></div>' +
        '<div class="field"><label>' + esc(t('username')) + '</label>' +
        '<input type="text" id="lg-user" autocomplete="username" required></div>' +
        '<div class="field"><label>' + esc(t('password')) + '</label>' +
        '<input type="password" id="lg-pass" autocomplete="current-password" required></div>' +
        '<button class="btn btn-primary" style="width:100%;justify-content:center" type="submit">' +
        esc(t('login')) + '</button>' +
      '</form></div>';
    $('#login-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await fetch('/api/login', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username: $('#lg-user').value, password: $('#lg-pass').value })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || t('invalid_login'));
        S.me = await api('/me');
        S.settings = await api('/settings');
        if (S.settings.language) setLang(S.settings.language);
        await refreshAll();
      } catch (err) {
        $('#login-error').innerHTML = '<div class="error-msg">' + esc(err.message) + '</div>';
      }
    };
  }

  // ---------------------------------------------------------------- dashboard
  async function renderDashboard(main) {
    const [sum, patients] = await Promise.all([api('/dashboard'), api('/patients')]);
    main.innerHTML =
      '<div class="page-header"><div><div class="page-title">' + esc(t('dashboard')) + '</div>' +
      '<div class="page-sub">' + fmtDate(todayISO(), { long: true }) + '</div></div>' +
      '<div class="header-actions">' +
        '<button class="btn btn-primary" id="qa-patient">' + esc(t('add_patient')) + '</button>' +
        '<button class="btn btn-ghost" id="qa-session">' + esc(t('add_session')) + '</button>' +
        '<button class="btn btn-ghost" id="qa-cal">' + esc(t('open_calendar')) + '</button>' +
      '</div></div>' +
      '<div class="summary-grid">' +
        '<div class="summary-card accent"><div class="num">' + (isFa() ? Jalali.faDigits(sum.active_patients) : sum.active_patients) + '</div><div class="lbl">' + esc(t('active_patients')) + '</div></div>' +
        '<div class="summary-card"><div class="num">' + (isFa() ? Jalali.faDigits(sum.today_appointments) : sum.today_appointments) + '</div><div class="lbl">' + esc(t('today_appointments')) + '</div></div>' +
        '<div class="summary-card"><div class="num">' + (isFa() ? Jalali.faDigits(sum.upcoming_count) : sum.upcoming_count) + '</div><div class="lbl">' + esc(t('upcoming')) + '</div></div>' +
        '<div class="summary-card"><div class="num" style="font-size:1.35rem">' + esc(fmtMoney(sum.pending_payments)) + '</div><div class="lbl">' + esc(t('pending_payments')) + '</div></div>' +
      '</div>' +
      '<div class="section-title">' + esc(t('todays_appointments')) + '</div>' +
      '<div class="today-list" id="today-list"></div>' +
      '<div class="section-title">' + esc(t('patients')) + '</div>' +
      '<div class="patient-grid" id="dash-grid"></div>';

    $('#qa-patient').onclick = () => patientForm(null, () => refreshAll());
    $('#qa-session').onclick = () => sessionForm(null, {}, () => refreshAll());
    $('#qa-cal').onclick = () => navigate('calendar');

    const todayEl = $('#today-list');
    const items = [];
    for (const o of sum.today_occurrences) {
      items.push({ time: o.start_time, who: o.patient_name,
        what: t('appointments') + (o.rescheduled ? ' · ' + t('rescheduled') : ''), pid: o.patient_id });
    }
    for (const s of sum.today_sessions) {
      items.push({ time: s.start_time, who: s.patient_name,
        what: '<span class="badge badge-' + s.status + '">' + esc(t(s.status)) + '</span>', pid: s.patient_id });
    }
    if (!items.length) todayEl.innerHTML = '<div class="empty-note">' + esc(t('no_appointments_today')) + '</div>';
    else {
      items.sort((a, b) => a.time.localeCompare(b.time));
      todayEl.innerHTML = items.map(i =>
        '<div class="today-item" data-pid="' + i.pid + '"><span class="time">' + esc(fmtTime(i.time)) +
        '</span><span class="who">' + esc(i.who) + '</span><span class="what">' + i.what + '</span></div>').join('');
      todayEl.querySelectorAll('.today-item').forEach(el =>
        el.onclick = () => navigate('patient', el.dataset.pid));
    }

    const grid = $('#dash-grid');
    if (!patients.length) grid.innerHTML = '<div class="empty-note">' + esc(t('no_patients')) + '</div>';
    else grid.innerHTML = patients.map(p => patientCardHTML(p)).join('');
    grid.querySelectorAll('.patient-card').forEach(el =>
      el.onclick = () => navigate('patient', el.dataset.pid));
  }

  function patientCardHTML(p) {
    return '<div class="patient-card" data-pid="' + p.id + '">' +
      '<div class="name">' + esc(p.full_name) + '</div>' +
      (p.tags.length ? '<div class="tag-row">' + p.tags.map(tg =>
        '<span class="tag" style="background:' + esc(tg.color) + '">' + esc(tg.name) + '</span>').join('') + '</div>' : '') +
      '<div class="meta">' +
        '<div class="row"><span class="k">' + esc(t('last_session')) + '</span><span>' + (p.last_session_date ? esc(fmtDate(p.last_session_date)) : '—') + '</span></div>' +
        '<div class="row"><span class="k">' + esc(t('next_visit')) + '</span><span>' + (p.next_appointment ? esc(fmtDate(p.next_appointment.date)) + ' ' + esc(fmtTime(p.next_appointment.time)) : '—') + '</span></div>' +
        '<div class="row"><span class="k">' + esc(t('price')) + '</span><span class="money">' + esc(fmtMoney(p.session_price)) + '</span></div>' +
      '</div></div>';
  }

  // ---------------------------------------------------------------- patients
  async function renderPatients(main) {
    main.innerHTML =
      '<div class="page-header"><div class="page-title">' + esc(t('patients')) + '</div>' +
      '<div class="header-actions"><button class="btn btn-primary" id="p-add">' + esc(t('add_patient')) + '</button></div></div>' +
      '<div class="filter-row">' +
        '<input class="search-input" id="p-search" placeholder="' + esc(t('search_patients')) + '">' +
        '<select id="p-tag"><option value="">' + esc(t('all_tags')) + '</option>' +
          S.tags.map(tg => '<option value="' + tg.id + '">' + esc(tg.name) + '</option>').join('') + '</select>' +
        '<label class="chip" id="p-arch-chip"><input type="checkbox" id="p-arch" style="width:auto;margin-inline-end:.3rem">' + esc(t('show_archived')) + '</label>' +
      '</div>' +
      '<div class="patient-grid" id="p-grid"></div>';
    $('#p-add').onclick = () => patientForm(null, loadList);
    let timer;
    const load = () => {
      clearTimeout(timer);
      timer = setTimeout(loadList, 250);
    };
    $('#p-search').oninput = load;
    $('#p-tag').onchange = loadList;
    $('#p-arch').onchange = loadList;
    async function loadList() {
      const params = new URLSearchParams();
      if ($('#p-search').value) params.set('search', $('#p-search').value);
      if ($('#p-tag').value) params.set('tag_id', $('#p-tag').value);
      if ($('#p-arch').checked) params.set('archived', 'true');
      const patients = await api('/patients?' + params.toString());
      const grid = $('#p-grid');
      if (!patients.length) grid.innerHTML = '<div class="empty-note">' + esc(t('no_patients')) + '</div>';
      else grid.innerHTML = patients.map(p => patientCardHTML(p)).join('');
      grid.querySelectorAll('.patient-card').forEach(el =>
        el.onclick = () => navigate('patient', el.dataset.pid));
    }
    await loadList();
  }

  // ---------------------------------------------------------------- patient form
  async function patientForm(patient, onDone) {
    const tagOpts = S.tags.map(tg => ({ value: tg.id, label: tg.name }));
    const curTags = patient ? patient.tags.map(tg => tg.id).map(String) : [];
    const body =
      '<div class="form-grid">' +
        fieldHTML({ id: 'pf_name', label: t('full_name'), type: 'text', value: patient ? patient.full_name : '', required: true, full: true }) +
        fieldHTML({ id: 'pf_phone', label: t('phone'), type: 'text', value: patient ? patient.phone : '' }) +
        fieldHTML({ id: 'pf_birth', label: t('birth_date'), type: 'date', value: patient ? patient.birth_date : '' }) +
        fieldHTML({ id: 'pf_day', label: t('weekly_day'), type: 'select', value: patient && patient.weekly_day != null ? patient.weekly_day : '',
          options: [{ value: '', label: '—' }].concat(DAY_KEYS.map((k, i) => ({ value: i, label: dayName(i) }))) }) +
        fieldHTML({ id: 'pf_time', label: t('weekly_time'), type: 'time', value: patient ? patient.weekly_time : '' }) +
        '<div class="full muted" id="pf-appt-hint" style="display:none"></div>' +
        fieldHTML({ id: 'pf_dur', label: t('session_duration'), type: 'number', value: patient ? patient.session_duration : S.settings.default_session_duration || 50 }) +
        fieldHTML({ id: 'pf_price', label: t('session_price'), type: 'number', value: patient ? patient.session_price : 0 }) +
        fieldHTML({ id: 'pf_tags', label: t('tags'), type: 'multiselect', value: curTags, options: tagOpts, full: true }) +
        fieldHTML({ id: 'pf_paypref', label: t('payment_preference'), type: 'text', value: patient ? patient.payment_preference : '', full: true }) +
        fieldHTML({ id: 'pf_notes', label: t('general_notes'), type: 'long_text', value: patient ? patient.notes : '', full: true }) +
        customFieldInputs('patient', patient ? patient.custom_values : null) +
      '</div>';
    const ov = openModal(patient ? t('edit') + ' — ' + patient.full_name : t('add_patient'), body,
      '<button class="btn btn-ghost" id="pf-cancel">' + esc(t('cancel')) + '</button>' +
      '<button class="btn btn-primary" id="pf-save">' + esc(t('save')) + '</button>');
    $('#pf-cancel', ov).onclick = () => ov.remove();
    // Show a hint when day + time are both filled on a new patient.
    const updateHint = () => {
      const hint = $('#pf-appt-hint', ov);
      if (!hint) return;
      const day = $('#pf_day', ov).value, time = $('#pf_time', ov).value;
      if (!patient && day !== '' && time) {
        hint.style.display = 'block';
        hint.textContent = isFa()
          ? 'با ذخیره، یک قرار هفتگی در تقویم نیز ساخته می‌شود.'
          : 'A recurring weekly calendar appointment will be created on save.';
      } else {
        hint.style.display = 'none';
      }
    };
    $('#pf_day', ov).addEventListener('change', updateHint);
    $('#pf_time', ov).addEventListener('change', updateHint);
    updateHint();
    $('#pf-save', ov).onclick = async () => {
      const v = formValues(ov, ['pf_name', 'pf_phone', 'pf_birth', 'pf_day', 'pf_time', 'pf_dur', 'pf_price', 'pf_tags', 'pf_paypref', 'pf_notes']);
      if (!v.pf_name.trim()) { toast(t('required_fields'), 'error'); return; }
      const data = {
        full_name: v.pf_name, phone: v.pf_phone, birth_date: v.pf_birth,
        weekly_day: v.pf_day === '' ? null : Number(v.pf_day), weekly_time: v.pf_time,
        session_duration: Number(v.pf_dur) || 50, session_price: Number(v.pf_price) || 0,
        payment_preference: v.pf_paypref, notes: v.pf_notes,
        tags: v.pf_tags.map(Number), custom_fields: collectCustomFields('patient', ov),
      };
      // If a weekly day + time were given, also create the recurring calendar
      // appointment so it shows up in the weekly calendar automatically.
      if (!patient && data.weekly_day != null && data.weekly_time) {
        data.create_appointment = true;
      }
      try {
        if (patient) await api('/patients/' + patient.id, { method: 'PATCH', body: data });
        else await api('/patients', { method: 'POST', body: data });
        ov.remove(); toast(t('saved'), 'ok');
        if (onDone) onDone(); else renderRoute();
      } catch (e) { toast(e.message, 'error'); }
    };
  }

  // ---------------------------------------------------------------- patient profile
  async function renderPatientProfile(main, pid) {
    const p = await api('/patients/' + pid);
    const defs = S.fieldDefs.patient.filter(f => !f.hidden && !f.removed);
    const customRows = defs.filter(f => p.custom_values[String(f.id)]).map(f =>
      '<div class="info-row"><span class="k">' + esc(f.label) + '</span><span class="v">' +
      esc(p.custom_values[String(f.id)]) + '</span></div>').join('');

    main.innerHTML =
      '<div class="page-header"><div>' +
        '<div class="page-title">' + esc(p.full_name) +
        (p.archived ? ' <span class="badge badge-cancelled">' + esc(t('archived')) + '</span>' : '') + '</div>' +
        '<div class="tag-row mt">' + p.tags.map(tg =>
          '<span class="tag" style="background:' + esc(tg.color) + '">' + esc(tg.name) + '</span>').join('') + '</div>' +
      '</div><div class="header-actions">' +
        '<button class="btn btn-primary" id="pp-session">' + esc(t('add_session')) + '</button>' +
        '<button class="btn btn-ghost" id="pp-edit">' + esc(t('edit')) + '</button>' +
        (p.archived
          ? '<button class="btn btn-ghost" id="pp-restore">' + esc(t('restore')) + '</button>'
          : '<button class="btn btn-danger" id="pp-archive">' + esc(t('archive')) + '</button>') +
      '</div></div>' +
      '<div class="profile-grid">' +
        '<div>' +
          '<div class="card card-pad"><div class="section-title" style="margin-top:0">' + esc(t('patient_profile')) + '</div>' +
            '<div class="info-row"><span class="k">' + esc(t('phone')) + '</span><span class="v">' + esc(p.phone || '—') + '</span></div>' +
            '<div class="info-row"><span class="k">' + esc(t('birth_date')) + '</span><span class="v">' + (p.birth_date ? esc(fmtDate(p.birth_date)) : '—') + '</span></div>' +
            '<div class="info-row"><span class="k">' + esc(t('weekly_day')) + '</span><span class="v">' + (p.weekly_day != null ? esc(dayName(p.weekly_day)) + ' ' + esc(fmtTime(p.weekly_time)) : '—') + '</span></div>' +
            '<div class="info-row"><span class="k">' + esc(t('session_duration')) + '</span><span class="v">' + esc(p.session_duration) + '</span></div>' +
            '<div class="info-row"><span class="k">' + esc(t('session_price')) + '</span><span class="v money">' + esc(fmtMoney(p.session_price)) + '</span></div>' +
            '<div class="info-row"><span class="k">' + esc(t('registration_date')) + '</span><span class="v">' + esc(fmtDate(p.registration_date)) + '</span></div>' +
            customRows +
          '</div>' +
          '<div class="card card-pad mt"><div class="section-title" style="margin-top:0">' + esc(t('general_notes')) + '</div>' +
            '<div class="notes-view">' + esc(p.notes || '—') + '</div></div>' +
        '</div>' +
        '<div>' +
          '<div class="section-title" style="margin-top:0">' + esc(t('session_history')) + '</div>' +
          '<div id="pp-sessions">' +
            (p.sessions.length ? p.sessions.map(s =>
              '<div class="session-item" data-sid="' + s.id + '">' +
                '<div class="top"><span class="date">' + esc(fmtDate(s.session_date)) + ' ' + esc(fmtTime(s.start_time)) + '</span>' +
                '<span class="badge badge-' + s.status + '">' + esc(t(s.status)) + '</span>' +
                (s.is_paid
                  ? '<span class="badge badge-paid">' + esc(t('paid')) + '</span>'
                  : '<span class="badge badge-unpaid">' + esc(t('unpaid')) + '</span>') +
                '<span class="muted" style="margin-inline-start:auto">' + esc(fmtMoney(s.amount_charged)) + '</span></div>' +
                (s.notes ? '<div class="notes-preview">' + esc(s.notes.slice(0, 180)) + (s.notes.length > 180 ? '…' : '') + '</div>' : '') +
              '</div>').join('')
              : '<div class="empty-note">' + esc(t('no_sessions')) + '</div>') +
          '</div>' +
        '</div>' +
      '</div>';

    $('#pp-edit').onclick = () => patientForm(p, () => renderRoute());
    $('#pp-session').onclick = () => sessionForm(null, { patient_id: p.id, patient_price: p.session_price }, () => renderRoute());
    if (p.archived) {
      $('#pp-restore').onclick = () => confirmDialog(t('restore_confirm'), async () => {
        await api('/patients/' + p.id + '/archive?archived=false', { method: 'POST' });
        toast(t('saved'), 'ok'); renderRoute();
      });
    } else {
      $('#pp-archive').onclick = () => confirmDialog(t('archive_confirm'), async () => {
        await api('/patients/' + p.id + '/archive?archived=true', { method: 'POST' });
        toast(t('saved'), 'ok'); navigate('patients');
      });
    }
    document.querySelectorAll('.session-item').forEach(el =>
      el.onclick = () => sessionDetail(Number(el.dataset.sid), () => renderRoute()));
  }

  // ---------------------------------------------------------------- session form
  async function sessionForm(session, defaults, onDone) {
    const patients = session ? null : await api('/patients');
    const patientId = session ? session.patient_id : (defaults.patient_id || '');
    const body =
      '<div class="form-grid">' +
        (session ? '' :
          fieldHTML({ id: 'sf_patient', label: t('full_name'), type: 'select', required: true, full: true,
            value: patientId,
            options: [{ value: '', label: '—' }].concat(patients.map(p => ({ value: p.id, label: p.full_name }))) })) +
        fieldHTML({ id: 'sf_date', label: t('session_date'), type: 'date', required: true,
          value: session ? session.session_date : (defaults.session_date || todayISO()) }) +
        fieldHTML({ id: 'sf_time', label: t('start_time'), type: 'time', required: true,
          value: session ? session.start_time : (defaults.start_time || '10:00') }) +
        fieldHTML({ id: 'sf_dur', label: t('duration'), type: 'number',
          value: session ? session.duration : (defaults.duration || S.settings.default_session_duration || 50) }) +
        fieldHTML({ id: 'sf_status', label: t('status'), type: 'select', value: session ? session.status : 'scheduled',
          options: SESSION_STATUSES.map(s => ({ value: s, label: t(s) })) }) +
        fieldHTML({ id: 'sf_amount', label: t('amount_charged'), type: 'number',
          attrs: ' min="0" step="1000" inputmode="numeric"',
          value: session ? session.amount_charged
            : (defaults.amount_charged != null ? defaults.amount_charged
              : (defaults.patient_price != null ? defaults.patient_price : '')) }) +
        fieldHTML({ id: 'sf_paid', label: t('session_paid'), type: 'checkbox',
          value: session ? !!session.is_paid : false, full: true }) +
        fieldHTML({ id: 'sf_notes', label: t('session_notes'), type: 'long_text', full: true,
          value: session ? session.notes : '' }) +
        fieldHTML({ id: 'sf_partner_notes', label: t('partner_notes'), type: 'long_text', full: true,
          value: session ? (session.partner_notes || '') : '' }) +
        customFieldInputs('session', session ? session.custom_values : null) +
      '</div>' +
      '<div id="sf-dup" style="display:none" class="error-msg mt">' + esc(t('duplicate_warning')) + '</div>';
    const ov = openModal(session ? t('edit_session') : t('new_session'), body,
      '<button class="btn btn-ghost" id="sf-cancel">' + esc(t('cancel')) + '</button>' +
      '<button class="btn btn-primary" id="sf-save">' + esc(t('save')) + '</button>');
    $('#sf-cancel', ov).onclick = () => ov.remove();

    // Duplicate guard
    const checkDup = async () => {
      const pid = session ? session.patient_id : Number($('#sf_patient', ov).value);
      const warn = $('#sf-dup', ov);
      warn.style.display = 'none';
      if (!pid) return;
      try {
        const list = await api('/sessions?patient_id=' + pid +
          '&from_date=' + $('#sf_date', ov).value + '&to_date=' + $('#sf_date', ov).value);
        const dup = list.find(s => s.start_time === $('#sf_time', ov).value &&
          (!session || s.id !== session.id) &&
          ['scheduled', 'completed', 'rescheduled'].includes(s.status));
        if (dup) warn.style.display = 'block';
      } catch (e) { /* ignore */ }
    };
    if (!session) {
      ['sf_patient', 'sf_date', 'sf_time'].forEach(id =>
        $('#' + id, ov).onchange = checkDup);
    }

    $('#sf-save', ov).onclick = async () => {
      const v = formValues(ov, ['sf_patient', 'sf_date', 'sf_time', 'sf_dur', 'sf_status', 'sf_amount', 'sf_paid', 'sf_notes', 'sf_partner_notes']);
      const pid = session ? session.patient_id : Number(v.sf_patient);
      if (!pid || !v.sf_date || !v.sf_time) { toast(t('required_fields'), 'error'); return; }
      const data = {
        session_date: v.sf_date, start_time: v.sf_time,
        duration: Number(v.sf_dur) || 50, status: v.sf_status,
        notes: v.sf_notes, partner_notes: v.sf_partner_notes,
        is_paid: !!v.sf_paid, custom_fields: collectCustomFields('session', ov),
      };
      if (v.sf_amount !== '') data.amount_charged = Number(v.sf_amount);
      try {
        if (session) await api('/sessions/' + session.id, { method: 'PATCH', body: data });
        else {
          data.patient_id = pid;
          if (data.appointment_id == null && defaults.appointment_id) data.appointment_id = defaults.appointment_id;
          await api('/sessions', { method: 'POST', body: data });
        }
        ov.remove(); toast(t('saved'), 'ok');
        if (onDone) onDone(); else renderRoute();
      } catch (e) { toast(e.message, 'error'); }
    };
  }

  // ---------------------------------------------------------------- session detail (full page)
  async function sessionDetail(sid, onDone) {
    const s = await api('/sessions/' + sid);
    const defs = S.fieldDefs.session.filter(f => !f.hidden && !f.removed);
    const main = $('#main');
    main.classList.add('main-wide');

    // Custom field inputs for the 10% column
    const customInputs = defs.map(f => {
      const val = (s.custom_values || {})[String(f.id)] || '';
      const opts = (f.field_type === 'dropdown' || f.field_type === 'multiselect')
        ? JSON.parse(f.options).map(o => ({ value: o, label: o })) : [];
      let type = f.field_type;
      if (f.field_type === 'short_text') type = 'text';
      return '<div class="sd-field"><label>' + esc(f.label) + '</label>' +
        (type === 'long_text'
          ? '<textarea id="sdc_' + f.id + '" rows="3">' + esc(val) + '</textarea>'
          : type === 'checkbox'
            ? '<div class="check-row"><input type="checkbox" id="sdc_' + f.id + '"' + (val ? ' checked' : '') + '></div>'
            : '<input type="' + (type === 'number' ? 'number' : type === 'date' ? 'date' : 'text') + '" id="sdc_' + f.id + '" value="' + esc(val) + '">') +
        '</div>';
    }).join('');

    main.innerHTML =
      '<div class="page-header">' +
        '<div><div class="page-title">' + esc(s.patient_name) + '</div>' +
        '<div class="page-sub">' + esc(fmtDate(s.session_date, { long: true })) + ' · ' + esc(fmtTime(s.start_time)) +
        ' · <span class="badge badge-' + s.status + '">' + esc(t(s.status)) + '</span></div></div>' +
        '<div class="header-actions">' +
          '<button class="btn btn-ghost" id="sd-back">' + esc(t('close')) + '</button>' +
          (s.status !== 'completed' ? '<button class="btn btn-ghost" id="sd-complete">' + esc(t('mark_completed')) + '</button>' : '') +
          '<button class="btn btn-primary" id="sd-save">' + esc(t('save')) + '</button>' +
        '</div>' +
      '</div>' +
      '<div class="sd-layout">' +
        // ---- column 1 (10%): additional data
        '<div class="sd-col sd-col-side">' +
          '<div class="card card-pad sd-detail-card">' +
            '<div class="sd-col-title">' + esc(t('session_details')) + '</div>' +
            '<div class="sd-detail-block">' +
              '<div class="sd-detail-label">' + esc(t('duration')) + '</div>' +
              '<div class="sd-detail-value">' + esc(s.duration) + ' ′</div>' +
            '</div>' +
            '<div class="sd-detail-block">' +
              '<div class="sd-detail-label">' + esc(t('amount_charged')) + '</div>' +
              '<div class="sd-detail-value money">' + esc(fmtMoney(s.amount_charged)) + '</div>' +
            '</div>' +
            '<div class="sd-detail-block sd-detail-check">' +
              '<label class="sd-paid-label"><input type="checkbox" id="sd-paid"' + (s.is_paid ? ' checked' : '') + '>' +
              '<span>' + esc(t('session_paid')) + '</span></label>' +
              '<div id="sd-pay-detail" style="display:' + (s.is_paid ? 'block' : 'none') + '">' +
                '<div class="sd-detail-sub">' +
                  '<div class="sd-detail-label">' + esc(t('payment_method')) + '</div>' +
                  '<select id="sd-method">' +
                    PAYMENT_METHODS.map(m => '<option value="' + m + '"' +
                      ((s.payment_method || S.settings.default_payment_method || 'transfer') === m ? ' selected' : '') + '>' +
                      esc(t(m)) + '</option>').join('') +
                  '</select>' +
                '</div>' +
                '<div class="sd-detail-sub">' +
                  '<div class="sd-detail-label">' + esc(t('payment_date')) + '</div>' +
                  '<input type="date" id="sd-paydate" value="' + esc(s.payment_date || todayISO()) + '">' +
                '</div>' +
              '</div>' +
            '</div>' +
          '</div>' +
          (customInputs ? '<div class="card card-pad mt"><div class="sd-col-title">' + esc(t('custom_field')) + '</div>' + customInputs + '</div>' : '') +
        '</div>' +
        // ---- column 2 (60%): session notes
        '<div class="sd-col sd-col-main">' +
          '<div class="card card-pad sd-notes-card">' +
            '<div class="sd-col-title">' + esc(t('session_notes')) + '</div>' +
            '<textarea id="sd-notes" class="sd-textarea">' + esc(s.notes) + '</textarea>' +
          '</div>' +
        '</div>' +
        // ---- column 3 (30%): partner notes
        '<div class="sd-col sd-col-partner">' +
          '<div class="card card-pad sd-notes-card">' +
            '<div class="sd-col-title">' + esc(t('partner_notes')) + '</div>' +
            '<textarea id="sd-partner-notes" class="sd-textarea">' + esc(s.partner_notes || '') + '</textarea>' +
          '</div>' +
        '</div>' +
      '</div>';

    $('#sd-paid').onchange = () => {
      $('#sd-pay-detail').style.display = $('#sd-paid').checked ? 'block' : 'none';
    };
    $('#sd-back').onclick = () => {
      main.classList.remove('main-wide');
      if (onDone) onDone(); else navigate('patients');
    };
    const compBtn = $('#sd-complete');
    if (compBtn) compBtn.onclick = async () => {
      await api('/sessions/' + sid, { method: 'PATCH', body: { status: 'completed' } });
      toast(t('saved'), 'ok'); if (onDone) onDone(); else renderRoute();
    };
    $('#sd-save').onclick = async () => {
      const custom = {};
      for (const f of defs) {
        const el = $('#sdc_' + f.id);
        if (!el) continue;
        custom[String(f.id)] = el.type === 'checkbox' ? (el.checked ? '1' : '') : el.value;
      }
      const paidNow = $('#sd-paid').checked;
      await api('/sessions/' + sid, { method: 'PATCH', body: {
        notes: $('#sd-notes').value,
        partner_notes: $('#sd-partner-notes').value,
        is_paid: paidNow,
        payment_method: paidNow ? $('#sd-method').value : '',
        payment_date: paidNow ? $('#sd-paydate').value : '',
        custom_fields: custom } });
      toast(t('saved'), 'ok');
      if (onDone) onDone(); else renderRoute();
    };
    // Auto-grow textareas to fill the column height.
    // The listener is removed whenever the page content is replaced, so
    // repeated visits do not pile up stale handlers.
    const growFns = [];
    main.querySelectorAll('.sd-textarea').forEach(ta => {
      const grow = () => { ta.style.height = 'auto'; ta.style.height = Math.max(320, ta.parentElement.clientHeight - 70) + 'px'; };
      grow();
      growFns.push(grow);
      window.addEventListener('resize', grow);
    });
    const prevCleanup = window.__pmPageCleanup;
    if (prevCleanup) prevCleanup();
    window.__pmPageCleanup = () => {
      growFns.forEach(fn => window.removeEventListener('resize', fn));
      window.__pmPageCleanup = null;
    };
  }

  // ---------------------------------------------------------------- calendar
  async function renderCalendar(main) {
    if (!S.calWeekStart) S.calWeekStart = weekStartOf(todayISO());
    const from = S.calWeekStart, to = addDays(from, 6);
    const data = await api('/calendar?from_date=' + from + '&to_date=' + to);
    S.calData = data;
    const today = todayISO();
    const days = [];
    for (let i = 0; i < 7; i++) days.push(addDays(from, i));

    const label = isFa()
      ? Jalali.formatJalaali(from, { faDigits: true, monthName: true }) + ' – ' + Jalali.formatJalaali(to, { faDigits: true, monthName: true })
      : fmtDate(from, { long: true }) + ' – ' + fmtDate(to, { long: true });

    main.innerHTML =
      '<div class="page-header">' +
        '<div class="page-title">' + esc(t('calendar')) + '</div>' +
        '<div class="cal-nav">' +
          '<button class="btn btn-ghost btn-sm" id="cal-prev">' + esc(t('prev_week')) + '</button>' +
          '<button class="btn btn-ghost btn-sm" id="cal-today">' + esc(t('today')) + '</button>' +
          '<button class="btn btn-ghost btn-sm" id="cal-next">' + esc(t('next_week')) + '</button>' +
          '<div class="cal-label">' + esc(label) + '</div>' +
        '</div>' +
      '</div>' +
      '<div class="cal-grid" id="cal-grid"></div>' +
      '<div class="cal-legend">' +
        '<span><span class="sw" style="background:var(--appt)"></span>' + esc(t('appointments')) + '</span>' +
        '<span><span class="sw" style="background:var(--sess)"></span>' + esc(t('sessions')) + '</span>' +
        '<span><span class="sw" style="background:var(--pers)"></span>' + esc(t('personal_events')) + '</span>' +
      '</div>' +
      '<p class="muted mt">' + esc(t('click_slot_hint')) + '</p>';

    $('#cal-prev').onclick = () => { S.calWeekStart = addDays(from, -7); renderRoute(); };
    $('#cal-next').onclick = () => { S.calWeekStart = addDays(from, 7); renderRoute(); };
    $('#cal-today').onclick = () => { S.calWeekStart = weekStartOf(todayISO()); renderRoute(); };

    const grid = $('#cal-grid');
    // Fixed day-header row + scrollable 24-hour body.
    let headHTML = '<div class="cal-head-corner"></div>';
    for (let i = 0; i < 7; i++) {
      const d = days[i];
      const wd = weekdayOf(d);
      const j = isFa() ? Jalali.formatJalaali(d, { faDigits: true }) : fmtDate(d);
      const dnum = isFa()
        ? Jalali.formatJalaali(d, { faDigits: true }).split('/').pop()
        : d.split('-')[2];
      headHTML += '<div class="cal-head' + (d === today ? ' today-col' : '') + '">' +
        esc(t(DAY_KEYS[wd])) + '<span class="dnum">' + esc(dnum) + '</span>' +
        '<span style="font-size:.68rem;font-weight:400">' + esc(j) + '</span></div>';
    }
    const headRow = document.createElement('div');
    headRow.className = 'cal-head-row';
    headRow.innerHTML = headHTML;
    grid.innerHTML = '';
    grid.appendChild(headRow);
    const body = document.createElement('div');
    body.className = 'cal-body';
    let html = '';
    for (let h = CAL_START_HOUR; h < CAL_END_HOUR; h++) {
      html += '<div class="cal-time">' + esc(fmtTime(String(h).padStart(2, '0') + ':00')) + '</div>';
      for (const d of days) {
        html += '<div class="cal-cell' + (d === today ? ' today-col' : '') + '" data-date="' + d + '" data-hour="' + h + '"></div>';
      }
    }
    body.innerHTML = html;
    grid.appendChild(body);
    // Scroll to a sensible opening hour (07:00) instead of midnight.
    body.scrollTop = 7 * SLOT_H;

    // Place events
    function placeEvent(item, cls, text, onclick) {
      const cell = grid.querySelector('.cal-cell[data-date="' + item.date + '"]');
      if (!cell) return;
      const startMin = timeToMin(item.start_time);
      const top = (startMin - CAL_START_HOUR * 60) / 60 * SLOT_H;
      if (top < -SLOT_H || top > (CAL_END_HOUR - CAL_START_HOUR) * SLOT_H) return;
      const el = document.createElement('div');
      el.className = 'cal-event ' + cls;
      el.style.top = Math.max(0, top) + 'px';
      el.style.height = Math.max(22, ((item.duration || 50) / 60) * SLOT_H - 3) + 'px';
      el.innerHTML = '<div>' + esc(fmtTime(item.start_time)) + '</div><div>' + esc(text) + '</div>';
      el.onclick = (e) => { e.stopPropagation(); onclick(); };
      cell.appendChild(el);
    }

    for (const o of data.appointments) {
      placeEvent(o, 'appt', o.patient_name, () => appointmentMenu(o));
    }
    for (const s of data.sessions) {
      placeEvent(s, 'sess ' + s.status, s.patient_name, () => sessionDetail(s.id, () => renderRoute()));
    }
    for (const ev of data.personal) {
      placeEvent(ev, 'pers', ev.title, () => personalEventForm(ev, () => renderRoute()));
    }

    grid.querySelectorAll('.cal-cell').forEach(cell =>
      cell.onclick = () => slotMenu(cell.dataset.date, Number(cell.dataset.hour)));
  }

  function slotMenu(dateISO, hour) {
    const body =
      '<div class="form-grid">' +
        '<button class="btn btn-ghost full" id="sm-appt" style="justify-content:center">' + esc(t('new_appointment')) + '</button>' +
        '<button class="btn btn-ghost full" id="sm-session" style="justify-content:center">' + esc(t('new_session')) + '</button>' +
        '<button class="btn btn-ghost full" id="sm-personal" style="justify-content:center">' + esc(t('new_personal_event')) + '</button>' +
      '</div>';
    const ov = openModal(fmtDate(dateISO) + ' ' + fmtTime(String(hour).padStart(2, '0') + ':00'), body);
    $('#sm-appt', ov).onclick = () => { ov.remove(); appointmentForm(null, { date: dateISO, time: minToTime(hour * 60) }, () => renderRoute()); };
    $('#sm-session', ov).onclick = () => { ov.remove(); sessionForm(null, { session_date: dateISO, start_time: minToTime(hour * 60) }, () => renderRoute()); };
    $('#sm-personal', ov).onclick = () => { ov.remove(); personalEventForm(null, { date: dateISO, time: minToTime(hour * 60) }, () => renderRoute()); };
  }

  function appointmentMenu(occ) {
    const body =
      '<div class="info-row"><span class="k">' + esc(t('full_name')) + '</span><span class="v">' + esc(occ.patient_name) + '</span></div>' +
      '<div class="info-row"><span class="k">' + esc(t('session_date')) + '</span><span class="v">' + esc(fmtDate(occ.date)) + ' ' + esc(fmtTime(occ.start_time)) + '</span></div>' +
      '<div class="divider"></div>' +
      '<div class="form-grid">' +
        '<button class="btn btn-ghost full" id="am-session" style="justify-content:center">' + esc(t('new_session')) + '</button>' +
        '<button class="btn btn-ghost full" id="am-edit" style="justify-content:center">' + esc(t('edit_appointment')) + '</button>' +
        (occ.cancelled ? '' :
          '<button class="btn btn-danger full" id="am-cancel" style="justify-content:center">' + esc(t('cancel_occurrence')) + '</button>') +
      '</div>';
    const ov = openModal(t('appointments'), body);
    $('#am-session', ov).onclick = () => { ov.remove(); sessionForm(null, {
      patient_id: occ.patient_id, session_date: occ.date, start_time: occ.start_time,
      duration: occ.duration, appointment_id: occ.appointment_id }, () => renderRoute()); };
    $('#am-edit', ov).onclick = () => { ov.remove(); appointmentForm(occ, {}, () => renderRoute()); };
    const c = $('#am-cancel', ov);
    if (c) c.onclick = () => { ov.remove(); exceptionForm(occ, 'cancelled'); };
  }

  async function exceptionForm(occ, action) {
    const body =
      '<div class="form-grid">' +
        (action === 'rescheduled' ?
          fieldHTML({ id: 'ex_date', label: t('new_date'), type: 'date', value: occ.date, required: true }) +
          fieldHTML({ id: 'ex_time', label: t('new_time'), type: 'time', value: occ.start_time }) : '') +
        fieldHTML({ id: 'ex_note', label: t('exception_note'), type: 'text', full: true }) +
      '</div>';
    const ov = openModal(action === 'cancelled' ? t('cancel_occurrence') : t('reschedule'), body,
      '<button class="btn btn-ghost" id="ex-cancel">' + esc(t('cancel')) + '</button>' +
      '<button class="btn btn-primary" id="ex-save">' + esc(t('save')) + '</button>');
    $('#ex-cancel', ov).onclick = () => ov.remove();
    $('#ex-save', ov).onclick = async () => {
      const v = formValues(ov, ['ex_date', 'ex_time', 'ex_note']);
      try {
        await api('/appointments/' + occ.appointment_id + '/exceptions', { method: 'POST', body: {
          exception_date: occ.date, action: action,
          new_date: v.ex_date || '', new_time: v.ex_time || '', note: v.ex_note } });
        ov.remove(); toast(t('saved'), 'ok'); renderRoute();
      } catch (e) { toast(e.message, 'error'); }
    };
  }

  async function appointmentForm(occ, defaults, onDone) {
    const patients = await api('/patients');
    const appt = occ ? (await api('/appointments?include_inactive=true')).find(a => a.id === occ.appointment_id) : null;
    const body =
      '<div class="form-grid">' +
        (appt ? '' :
          fieldHTML({ id: 'af_patient', label: t('full_name'), type: 'select', required: true, full: true,
            options: [{ value: '', label: '—' }].concat(patients.map(p => ({ value: p.id, label: p.full_name }))) })) +
        fieldHTML({ id: 'af_day', label: t('day_of_week'), type: 'select', required: true,
          value: appt ? appt.day_of_week : weekdayOf(defaults.date || todayISO()),
          options: DAY_KEYS.map((k, i) => ({ value: i, label: dayName(i) })) }) +
        fieldHTML({ id: 'af_time', label: t('start_time'), type: 'time', required: true,
          value: appt ? appt.start_time : (defaults.time || '10:00') }) +
        fieldHTML({ id: 'af_dur', label: t('duration'), type: 'number', value: appt ? appt.duration : 50 }) +
        fieldHTML({ id: 'af_from', label: t('active_from'), type: 'date', required: true,
          value: appt ? appt.active_from : (defaults.date || todayISO()) }) +
        fieldHTML({ id: 'af_until', label: t('active_until'), type: 'date', value: appt ? appt.active_until : '' }) +
        fieldHTML({ id: 'af_desc', label: t('appointment_desc'), type: 'text', full: true,
          value: appt ? appt.description : '' }) +
      '</div>' +
      (appt ? '<div class="divider"></div><div class="flex-between mb"><b style="font-size:.88rem">' + esc(t('appointments')) + '</b></div>' +
        (appt.exceptions.length ? appt.exceptions.map(ex =>
          '<div class="info-row"><span class="k">' + esc(fmtDate(ex.exception_date)) + '</span>' +
          '<span class="v">' + esc(t(ex.action === 'cancelled' ? 'cancelled' : 'rescheduled')) +
          (ex.new_date ? ' → ' + esc(fmtDate(ex.new_date)) + ' ' + esc(ex.new_time) : '') +
          ' <button class="btn btn-sm btn-danger" data-exdel="' + ex.id + '">&times;</button></span></div>').join('')
          : '<div class="muted">' + esc(t('no_data')) + '</div>') :
        '');
    const ov = openModal(appt ? t('edit_appointment') : t('new_appointment'), body,
      (appt ? '<button class="btn btn-danger" id="af-delete">' + esc(t('delete')) + '</button>' : '') +
      '<button class="btn btn-ghost" id="af-cancel">' + esc(t('cancel')) + '</button>' +
      '<button class="btn btn-primary" id="af-save">' + esc(t('save')) + '</button>');
    $('#af-cancel', ov).onclick = () => ov.remove();
    const del = $('#af-delete', ov);
    if (del) del.onclick = () => confirmDialog(t('delete') + '?', async () => {
      await api('/appointments/' + appt.id, { method: 'DELETE' });
      ov.remove(); toast(t('deleted'), 'ok'); onDone();
    });
    ov.querySelectorAll('[data-exdel]').forEach(b => b.onclick = async () => {
      await api('/appointments/exceptions/' + b.dataset.exdel, { method: 'DELETE' });
      ov.remove(); renderRoute();
    });
    $('#af-save', ov).onclick = async () => {
      const v = formValues(ov, ['af_patient', 'af_day', 'af_time', 'af_dur', 'af_from', 'af_until', 'af_desc']);
      if (!v.af_time || !v.af_from || (!appt && !v.af_patient)) { toast(t('required_fields'), 'error'); return; }
      const data = {
        day_of_week: Number(v.af_day), start_time: v.af_time,
        duration: Number(v.af_dur) || 50, active_from: v.af_from,
        active_until: v.af_until || '', description: v.af_desc,
      };
      try {
        if (appt) await api('/appointments/' + appt.id, { method: 'PATCH', body: data });
        else {
          data.patient_id = Number(v.af_patient);
          await api('/appointments', { method: 'POST', body: data });
        }
        ov.remove(); toast(t('saved'), 'ok'); onDone();
      } catch (e) { toast(e.message, 'error'); }
    };
  }

  function personalEventForm(ev, defaults, onDone) {
    const isNew = !ev || ev.id == null;
    const body =
      '<div class="form-grid">' +
        fieldHTML({ id: 'ev_title', label: t('event_title'), type: 'text', required: true, full: true,
          value: ev ? ev.title : '' }) +
        fieldHTML({ id: 'ev_date', label: t('session_date'), type: 'date', required: true,
          value: ev ? ev.event_date : (defaults.date || todayISO()) }) +
        fieldHTML({ id: 'ev_time', label: t('start_time'), type: 'time', required: true,
          value: ev ? ev.start_time : (defaults.time || '10:00') }) +
        fieldHTML({ id: 'ev_dur', label: t('duration'), type: 'number', value: ev ? ev.duration : 60 }) +
        fieldHTML({ id: 'ev_cat', label: t('event_category'), type: 'select',
          value: ev ? ev.category : 'personal_meeting',
          options: PERSONAL_CATS.map(c => ({ value: c, label: t(c) })) }) +
        fieldHTML({ id: 'ev_repeat', label: t('repeat_weekly'), type: 'checkbox', value: ev ? !!ev.repeat_weekly : false, full: true }) +
        fieldHTML({ id: 'ev_until', label: t('repeat_until'), type: 'date', value: ev ? ev.repeat_until : '', full: true }) +
        fieldHTML({ id: 'ev_desc', label: t('description'), type: 'long_text', value: ev ? ev.description : '', full: true }) +
      '</div>';
    const ov = openModal(isNew ? t('new_personal_event') : t('edit_personal_event'), body,
      (isNew ? '' : '<button class="btn btn-danger" id="ev-delete">' + esc(t('delete')) + '</button>') +
      '<button class="btn btn-ghost" id="ev-cancel">' + esc(t('cancel')) + '</button>' +
      '<button class="btn btn-primary" id="ev-save">' + esc(t('save')) + '</button>');
    $('#ev-cancel', ov).onclick = () => ov.remove();
    const del = $('#ev-delete', ov);
    if (del) del.onclick = () => confirmDialog(t('delete') + '?', async () => {
      await api('/personal-events/' + ev.id, { method: 'DELETE' });
      ov.remove(); toast(t('deleted'), 'ok'); onDone();
    });
    $('#ev-save', ov).onclick = async () => {
      const v = formValues(ov, ['ev_title', 'ev_date', 'ev_time', 'ev_dur', 'ev_cat', 'ev_repeat', 'ev_until', 'ev_desc']);
      if (!v.ev_title || !v.ev_date || !v.ev_time) { toast(t('required_fields'), 'error'); return; }
      const data = {
        title: v.ev_title, event_date: v.ev_date, start_time: v.ev_time,
        duration: Number(v.ev_dur) || 60, category: v.ev_cat,
        repeat_weekly: !!v.ev_repeat, repeat_until: v.ev_until || '', description: v.ev_desc,
      };
      try {
        if (isNew) await api('/personal-events', { method: 'POST', body: data });
        else await api('/personal-events/' + ev.id, { method: 'PATCH', body: data });
        ov.remove(); toast(t('saved'), 'ok'); onDone();
      } catch (e) { toast(e.message, 'error'); }
    };
  }

  // ---------------------------------------------------------------- payments
  async function renderPayments(main) {
    const sessions = await api('/sessions');
    // Only sessions with a charge are interesting here; skip cancelled.
    const rows = sessions.filter(s => s.status !== 'cancelled');
    const paid = rows.filter(s => s.is_paid);
    const unpaid = rows.filter(s => !s.is_paid);
    const sumPaid = paid.reduce((a, s) => a + Number(s.amount_charged || 0), 0);
    const sumUnpaid = unpaid.reduce((a, s) => a + Number(s.amount_charged || 0), 0);

    main.innerHTML =
      '<div class="page-header"><div class="page-title">' + esc(t('payments')) + '</div></div>' +
      '<div class="summary-grid">' +
        '<div class="summary-card accent"><div class="num" style="font-size:1.3rem">' + esc(fmtMoney(sumPaid)) + '</div><div class="lbl">' + esc(t('total_paid')) + '</div></div>' +
        '<div class="summary-card"><div class="num" style="font-size:1.3rem;color:var(--danger)">' + esc(fmtMoney(sumUnpaid)) + '</div><div class="lbl">' + esc(t('pending_payments')) + '</div></div>' +
        '<div class="summary-card"><div class="num">' + (isFa() ? Jalali.faDigits(paid.length) : paid.length) + '</div><div class="lbl">' + esc(t('paid_count')) + '</div></div>' +
        '<div class="summary-card"><div class="num">' + (isFa() ? Jalali.faDigits(unpaid.length) : unpaid.length) + '</div><div class="lbl">' + esc(t('unpaid_count')) + '</div></div>' +
      '</div>' +
      '<div class="filter-row">' +
        '<label class="chip' + (S.payFilter === 'all' ? ' on' : '') + '" data-f="all">' + esc(t('all')) + '</label>' +
        '<label class="chip' + (S.payFilter === 'unpaid' ? ' on' : '') + '" data-f="unpaid">' + esc(t('unpaid')) + '</label>' +
        '<label class="chip' + (S.payFilter === 'paid' ? ' on' : '') + '" data-f="paid">' + esc(t('paid')) + '</label>' +
        '<input class="search-input" id="pay-search" placeholder="' + esc(t('search_patients')) + '">' +
      '</div>' +
      '<div class="card" id="pay-table-card"></div>';

    main.querySelectorAll('[data-f]').forEach(ch => ch.onclick = () => {
      S.payFilter = ch.dataset.f; renderRoute();
    });
    let timer;
    $('#pay-search').oninput = () => { clearTimeout(timer); timer = setTimeout(drawTable, 200); };

    function drawTable() {
      const q = ($('#pay-search').value || '').toLowerCase();
      let list = rows;
      if (S.payFilter === 'paid') list = list.filter(s => s.is_paid);
      if (S.payFilter === 'unpaid') list = list.filter(s => !s.is_paid);
      if (q) list = list.filter(s => s.patient_name.toLowerCase().includes(q));
      const card = $('#pay-table-card');
      if (!list.length) { card.innerHTML = '<div class="empty-note">' + esc(t('no_data')) + '</div>'; return; }
      card.innerHTML =
        '<table class="table pay-table"><thead><tr>' +
          '<th>' + esc(t('full_name')) + '</th>' +
          '<th>' + esc(t('session_date')) + '</th>' +
          '<th>' + esc(t('amount_charged')) + '</th>' +
          '<th>' + esc(t('payment_method')) + '</th>' +
          '<th>' + esc(t('payment_date')) + '</th>' +
          '<th>' + esc(t('payment_status')) + '</th>' +
          '<th></th>' +
        '</tr></thead><tbody>' +
        list.map(s =>
          '<tr class="clickable" data-sid="' + s.id + '">' +
            '<td><b>' + esc(s.patient_name) + '</b></td>' +
            '<td>' + esc(fmtDate(s.session_date)) + ' ' + esc(fmtTime(s.start_time)) + '</td>' +
            '<td class="money">' + esc(fmtMoney(s.amount_charged)) + '</td>' +
            '<td>' + (s.payment_method ? esc(t(s.payment_method)) : '—') + '</td>' +
            '<td>' + (s.payment_date ? esc(fmtDate(s.payment_date)) : '—') + '</td>' +
            '<td>' + (s.is_paid
              ? '<span class="badge badge-paid">' + esc(t('paid')) + '</span>'
              : '<span class="badge badge-unpaid">' + esc(t('unpaid')) + '</span>') + '</td>' +
            '<td><button class="btn btn-sm ' + (s.is_paid ? 'btn-ghost' : 'btn-primary') + '" data-toggle="' + s.id + '">' +
              esc(s.is_paid ? t('mark_unpaid') : t('mark_paid')) + '</button></td>' +
          '</tr>').join('') +
        '</tbody></table>';

      card.querySelectorAll('[data-toggle]').forEach(btn => btn.onclick = async (e) => {
        e.stopPropagation();
        const sid = Number(btn.dataset.toggle);
        const row = rows.find(x => x.id === sid);
        const newVal = !row.is_paid;
        const body = newVal
          ? '<div class="form-grid">' +
              fieldHTML({ id: 'pt_amount', label: t('amount_charged'), type: 'number',
                attrs: ' min="0" step="1000" inputmode="numeric"', value: row.amount_charged, full: true }) +
              fieldHTML({ id: 'pt_method', label: t('payment_method'), type: 'select',
                value: row.payment_method || S.settings.default_payment_method || 'transfer',
                options: PAYMENT_METHODS.map(m => ({ value: m, label: t(m) })) }) +
              fieldHTML({ id: 'pt_date', label: t('payment_date'), type: 'date',
                value: row.payment_date || todayISO() }) +
            '</div>'
          : '<p style="font-size:.92rem">' + esc(t('mark_unpaid_confirm')) + '</p>';
        const ov = openModal(newVal ? t('mark_paid') : t('mark_unpaid'), body,
          '<button class="btn btn-ghost" id="pt-cancel">' + esc(t('cancel')) + '</button>' +
          '<button class="btn btn-primary" id="pt-save">' + esc(t('save')) + '</button>');
        $('#pt-cancel', ov).onclick = () => ov.remove();
        $('#pt-save', ov).onclick = async () => {
          try {
            if (newVal) {
              const v = formValues(ov, ['pt_amount', 'pt_method', 'pt_date']);
              await api('/sessions/' + sid, { method: 'PATCH', body: {
                is_paid: true,
                amount_charged: v.pt_amount === '' ? row.amount_charged : Number(v.pt_amount),
                payment_method: v.pt_method, payment_date: v.pt_date } });
            } else {
              await api('/sessions/' + sid, { method: 'PATCH', body: { is_paid: false } });
            }
            ov.remove(); toast(t('saved'), 'ok'); renderRoute();
          } catch (err) { toast(err.message, 'error'); }
        };
      });
      // Clicking the row (not the button) opens the session page.
      card.querySelectorAll('tr[data-sid]').forEach(tr => tr.onclick = () => {
        sessionDetail(Number(tr.dataset.sid), () => renderRoute());
      });
    }
    drawTable();
  }

  // ---------------------------------------------------------------- settings
  // ---------------------------------------------------------------- AI chat
  function chatBubble(role, content) {
    return '<div class="chat-msg ' + role + '"><div class="chat-bubble">' +
      esc(content) + '</div></div>';
  }

  // Short date/time label for conversation cards, e.g. "1404-10-25 16:30"
  function fmtConvTime(sqliteTs) {
    if (!sqliteTs) return '';
    const iso = sqliteTs.replace(' ', 'T');
    const d = new Date(iso + (iso.endsWith('Z') ? '' : 'Z'));
    if (isNaN(d)) return sqliteTs;
    const datePart = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') +
      '-' + String(d.getDate()).padStart(2, '0');
    const timePart = String(d.getHours()).padStart(2, '0') + ':' +
      String(d.getMinutes()).padStart(2, '0');
    if (isFa()) {
      try { return Jalali.formatJalaali(datePart, { faDigits: true }) + ' ' + timePart; }
      catch (e) { return datePart + ' ' + timePart; }
    }
    return datePart.split('-').reverse().join('/') + ' ' + timePart;
  }

  function chatPreview(text, words) {
    const w = String(text || '').trim().split(/\s+/);
    const s = w.slice(0, words || 25).join(' ');
    return s.length > 120 ? s.slice(0, 120) + '…' : s;
  }

  async function renderChat(main) {
    main.classList.add('main-wide');
    main.innerHTML =
      '<div class="page-header"><div>' +
        '<div class="page-title">' + esc(t('ai_chat')) + '</div>' +
        '<div class="page-sub" id="chat-sub">' + esc(t('chat_new_sub')) + '</div></div>' +
        '<div class="header-actions">' +
          '<button class="btn btn-primary" id="chat-new">' + esc(t('chat_new')) + '</button>' +
        '</div></div>' +
      '<div class="chat-layout">' +
        '<div class="chat-wrap card">' +
          '<div class="chat-log" id="chat-log"></div>' +
          '<form class="chat-input-row" id="chat-form">' +
            '<input type="text" id="chat-input" placeholder="' + esc(t('chat_placeholder')) + '" autocomplete="off" dir="' + (isFa() ? 'rtl' : 'ltr') + '">' +
            '<button class="btn btn-primary" id="chat-send" type="submit">' + esc(t('chat_send')) + '</button>' +
          '</form>' +
        '</div>' +
        '<aside class="chat-side">' +
          '<div class="chat-side-title">' + esc(t('chat_history')) + '</div>' +
          '<div class="chat-conv-list" id="chat-conv-list"></div>' +
        '</aside>' +
      '</div>';

    const log = $('#chat-log');
    const input = $('#chat-input');
    const sendBtn = $('#chat-send');
    const sub = $('#chat-sub');
    let busy = false;
    let currentCid = null;   // conversation currently open (null = new chat)
    let messages = [];

    function scrollBottom() { log.scrollTop = log.scrollHeight; }
    function paint(messages, waiting) {
      let html = messages.length
        ? messages.map(m => chatBubble(m.role, m.content)).join('')
        : '<div class="empty-note">' + esc(t('chat_empty')) + '</div>';
      if (waiting) {
        html += '<div class="chat-msg assistant"><div class="chat-bubble chat-waiting">' +
          '<span class="dot-pulse"></span><span class="dot-pulse"></span>' +
          '<span class="dot-pulse"></span> ' + esc(t('chat_thinking')) + '</div></div>';
      }
      log.innerHTML = html;
      scrollBottom();
    }
    function setBusy(v) {
      busy = v;
      input.disabled = v;
      sendBtn.disabled = v;
      sendBtn.textContent = v ? t('chat_waiting') : t('chat_send');
      sendBtn.title = v ? t('chat_waiting') : t('chat_send');
      if (!v) input.focus();
    }

    // ---- conversation list (right panel) ----
    async function refreshConvList() {
      const list = $('#chat-conv-list');
      let convs = [];
      try { convs = (await api('/chat/conversations')).conversations; } catch (e) { /* empty */ }
      if (!convs.length) {
        list.innerHTML = '<div class="chat-conv-empty">' + esc(t('chat_no_history')) + '</div>';
        return;
      }
      list.innerHTML = convs.map(c =>
        '<button class="chat-conv' + (c.id === currentCid ? ' active' : '') + '" data-cid="' + c.id + '">' +
          '<div class="chat-conv-top">' +
            '<span class="chat-conv-title">' + esc(c.title || t('chat_untitled')) + '</span>' +
            '<span class="chat-conv-del" data-del="' + c.id + '" title="' + esc(t('delete')) + '">×</span>' +
          '</div>' +
          '<div class="chat-conv-meta">' + esc(fmtConvTime(c.updated_at)) +
            ' · ' + esc(t('chat_msgs').replace('{n}', c.message_count)) + '</div>' +
          '<div class="chat-conv-preview">' + esc(chatPreview(c.last_message, 25)) + '</div>' +
        '</button>').join('');
      list.querySelectorAll('.chat-conv').forEach(el => {
        el.onclick = (e) => {
          if (e.target.dataset.del) return;
          openConversation(Number(el.dataset.cid));
        };
      });
      list.querySelectorAll('.chat-conv-del').forEach(el => {
        el.onclick = async (e) => {
          e.stopPropagation();
          const cid = Number(el.dataset.del);
          confirmDialog(t('chat_delete_confirm'), async () => {
            try {
              await api('/chat/conversations/' + cid, { method: 'DELETE' });
              if (cid === currentCid) newChat();
              refreshConvList();
              toast(t('deleted'), 'ok');
            } catch (err) { toast(err.message, 'error'); }
          });
        };
      });
    }

    async function openConversation(cid) {
      if (busy) return;
      try {
        const conv = await api('/chat/conversations/' + cid);
        currentCid = cid;
        messages = conv.messages;
        sub.textContent = conv.title || t('chat_untitled');
        paint(messages, false);
        refreshConvList();
      } catch (e) { toast(e.message, 'error'); }
    }

    function newChat() {
      currentCid = null;
      messages = [];
      sub.textContent = t('chat_new_sub');
      paint(messages, false);
      refreshConvList();
      input.focus();
    }

    $('#chat-new').onclick = () => { if (!busy) newChat(); };

    await refreshConvList();
    paint(messages, false);

    $('#chat-form').onsubmit = async (e) => {
      e.preventDefault();
      if (busy) return;
      const text = input.value.trim();
      if (!text) return;
      input.value = '';
      messages.push({ role: 'user', content: text });
      setBusy(true);
      paint(messages, true);
      try {
        const body = { message: text };
        if (currentCid) body.conversation_id = currentCid;
        const res = await api('/chat', { method: 'POST', body });
        messages.push({ role: 'assistant', content: res.reply });
        if (!currentCid && res.conversation_id) {
          currentCid = res.conversation_id;
          sub.textContent = chatPreview(text, 8);
        }
      } catch (err) {
        messages.push({ role: 'assistant', content: '⚠ ' + err.message });
      }
      setBusy(false);
      paint(messages, false);
      refreshConvList();
    };
    // Pick up a transcript sent from the Voice-to-text page.
    try {
      const pending = sessionStorage.getItem('pm_asr_pending');
      if (pending) {
        sessionStorage.removeItem('pm_asr_pending');
        input.value = pending;
        input.focus();
      }
    } catch (e) { /* ignore */ }
    $('#chat-input').focus();
  }


  // ------------------------------------------------------------ Voice to text
  // The user picks a voice file; it is sent to the configured ASR server
  // (Settings → Voice to text). The transcript can be copied or sent to
  // the AI chat.
  async function renderAsr(main) {
    main.innerHTML =
      '<div class="page-header"><div>' +
        '<div class="page-title">' + esc(t('asr_settings')) + '</div>' +
        '<div class="page-sub">' + esc(t('asr_sub')) + '</div></div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<div class="kv-inline">' +
          '<input type="file" id="asr-file" accept="audio/*,.wav,.mp3,.m4a,.ogg,.flac,.webm">' +
          '<button class="btn btn-primary" id="asr-go">' + esc(t('asr_convert')) + '</button>' +
        '</div>' +
        '<div class="muted mt" id="asr-status"></div>' +
      '</div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<h3>' + esc(t('asr_result')) + '</h3>' +
        '<textarea id="asr-text" rows="8" style="width:100%" dir="' + (isFa() ? 'rtl' : 'ltr') + '" placeholder="' + esc(t('asr_placeholder')) + '"></textarea>' +
        '<div class="kv-inline mt">' +
          '<button class="btn btn-primary btn-sm" id="asr-copy">' + esc(t('asr_copy')) + '</button>' +
          '<button class="btn btn-sm" id="asr-to-chat">' + esc(t('asr_to_chat')) + '</button>' +
        '</div>' +
      '</div></div>';

    const fileEl = $('#asr-file');
    const goBtn = $('#asr-go');
    const status = $('#asr-status');
    const textEl = $('#asr-text');

    goBtn.onclick = async () => {
      const file = fileEl.files && fileEl.files[0];
      if (!file) { status.textContent = t('asr_no_file'); return; }
      goBtn.disabled = true;
      status.textContent = t('asr_transcribing');
      try {
        const res = await api('/transcribe', {
          method: 'POST', body: file, raw: true,
          headers: { 'X-File-Name': encodeURIComponent(file.name) },
        });
        textEl.value = res.text || '';
        status.textContent = textEl.value ? t('asr_done') : t('asr_empty_result');
      } catch (e) {
        status.textContent = e.message;
      }
      goBtn.disabled = false;
    };

    $('#asr-copy').onclick = async () => {
      if (!textEl.value) return;
      try { await navigator.clipboard.writeText(textEl.value); toast(t('saved'), 'ok'); }
      catch (e) { textEl.select(); document.execCommand('copy'); }
    };

    $('#asr-to-chat').onclick = () => {
      if (!textEl.value) return;
      // Stash the transcript for the chat page to pick up, then navigate.
      try { sessionStorage.setItem('pm_asr_pending', textEl.value); } catch (e) { /* ignore */ }
      navigate('chat');
    };
  }


  async function renderSettings(main) {
    main.innerHTML =
      '<div class="page-header"><div class="page-title">' + esc(t('settings')) + '</div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<h3>' + esc(t('language')) + '</h3>' +
        '<div class="kv-inline">' +
          '<label class="chip' + (isFa() ? '' : ' on') + '" id="lang-en-chip">English</label>' +
          '<label class="chip' + (isFa() ? ' on' : '') + '" id="lang-fa-chip">فارسی</label>' +
        '</div></div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<h3>' + esc(t('ai_settings')) + '</h3>' +
        '<div class="form-grid" style="max-width:520px">' +
          fieldHTML({ id: 'ai-url', label: t('ai_server_url'), type: 'text', full: true, placeholder: 'https://api.example.com/v1' }) +
          fieldHTML({ id: 'ai-key', label: t('ai_api_key'), type: 'password', full: true }) +
          fieldHTML({ id: 'ai-model', label: t('ai_model'), type: 'text', full: true, placeholder: 'gpt-4o-mini' }) +
        '</div>' +
        '<div class="muted" id="ai-key-status"></div>' +
        '<button class="btn btn-primary btn-sm mt" id="ai-save">' + esc(t('save')) + '</button>' +
      '</div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<h3>' + esc(t('asr_settings')) + '</h3>' +
        '<div class="form-grid" style="max-width:520px">' +
          fieldHTML({ id: 'asr-url', label: t('ai_server_url'), type: 'text', full: true, placeholder: 'https://api.example.com/v1' }) +
          fieldHTML({ id: 'asr-key', label: t('ai_api_key'), type: 'password', full: true }) +
          fieldHTML({ id: 'asr-model', label: t('ai_model'), type: 'text', full: true, placeholder: 'whisper-large-v3' }) +
        '</div>' +
        '<div class="muted" id="asr-key-status"></div>' +
        '<button class="btn btn-primary btn-sm mt" id="asr-save">' + esc(t('save')) + '</button>' +
      '</div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<h3>' + esc(t('date_settings')) + '</h3>' +
        '<p class="muted">' + (isFa()
          ? 'درای حالت فارسی، تاریخ‌ها با تقویم جالی نمایش داده می‌شوند.'
          : 'Dates are stored in Gregorian ISO format and displayed in Jalali when Persian is selected.') + '</p>' +
      '</div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<h3>' + esc(t('default_duration')) + ' / ' + esc(t('default_payment_method')) + '</h3>' +
        '<div class="kv-inline">' +
          '<input type="number" id="set-dur" style="width:110px" value="' + esc(S.settings.default_session_duration || 50) + '">' +
          '<select id="set-paymethod" style="width:150px">' +
            PAYMENT_METHODS.map(m => '<option value="' + m + '"' +
              (S.settings.default_payment_method === m ? ' selected' : '') + '>' + esc(t(m)) + '</option>').join('') +
          '</select>' +
          '<button class="btn btn-primary btn-sm" id="set-save">' + esc(t('save')) + '</button>' +
        '</div></div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<div class="flex-between mb"><h3 style="margin:0">' + esc(t('tag_management')) + '</h3>' +
        '<button class="btn btn-sm btn-ghost" id="tag-add">' + esc(t('add_tag')) + '</button></div>' +
        '<div id="tag-list"></div></div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<div class="flex-between mb"><h3 style="margin:0">' + esc(t('custom_patient_fields')) + '</h3>' +
        '<button class="btn btn-sm btn-ghost" id="cf-add-patient">' + esc(t('add_field')) + '</button></div>' +
        '<div id="cf-patient-list"></div></div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<div class="flex-between mb"><h3 style="margin:0">' + esc(t('custom_session_fields')) + '</h3>' +
        '<button class="btn btn-sm btn-ghost" id="cf-add-session">' + esc(t('add_field')) + '</button></div>' +
        '<div id="cf-session-list"></div></div></div>' +
      '<div class="settings-section"><div class="card card-pad">' +
        '<h3>' + esc(t('change_password')) + '</h3>' +
        '<div class="form-grid" style="max-width:420px">' +
          fieldHTML({ id: 'pw-cur', label: t('current_password'), type: 'text', full: true }) +
          fieldHTML({ id: 'pw-new', label: t('new_password'), type: 'text', full: true }) +
        '</div>' +
        '<button class="btn btn-primary btn-sm mt" id="pw-save">' + esc(t('save')) + '</button>' +
      '</div></div>';

    $('#lang-en-chip').onclick = () => setSettingAndReload('language', 'en');
    $('#lang-fa-chip').onclick = () => setSettingAndReload('language', 'fa');
    $('#set-save').onclick = async () => {
      await api('/settings', { method: 'PUT', body: { key: 'default_session_duration', value: $('#set-dur').value } });
      await api('/settings', { method: 'PUT', body: { key: 'default_payment_method', value: $('#set-paymethod').value } });
      toast(t('saved'), 'ok'); refreshAll();
    };

    // AI assistant configuration (server URL, API key, model)
    try {
      const cfg = await api('/ai-config');
      $('#ai-url').value = cfg.server_url || '';
      $('#ai-model').value = cfg.model || '';
      $('#ai-key-status').textContent = cfg.has_api_key
        ? t('ai_key_set') + ' ' + cfg.api_key_masked : '';
    } catch (e) { /* config section stays empty */ }
    $('#ai-save').onclick = async () => {
      try {
        const body = { server_url: $('#ai-url').value.trim(),
                       model: $('#ai-model').value.trim() };
        const key = $('#ai-key').value;
        if (key) body.api_key = key;   // leave blank to keep the saved key
        await api('/ai-config', { method: 'PUT', body });
        $('#ai-key').value = '';
        toast(t('saved'), 'ok');
        const cfg = await api('/ai-config');
        $('#ai-key-status').textContent = cfg.has_api_key
          ? t('ai_key_set') + ' ' + cfg.api_key_masked : '';
      } catch (e) { toast(e.message, 'error'); }
    };
    // Voice-to-text (ASR) configuration (server URL, API key, model)
    try {
      const acfg = await api('/asr-config');
      $('#asr-url').value = acfg.server_url || '';
      $('#asr-model').value = acfg.model || '';
      $('#asr-key-status').textContent = acfg.has_api_key
        ? t('ai_key_set') + ' ' + acfg.api_key_masked : '';
    } catch (e) { /* asr section stays empty */ }
    $('#asr-save').onclick = async () => {
      try {
        const body = { server_url: $('#asr-url').value.trim(),
                       model: $('#asr-model').value.trim() };
        const key = $('#asr-key').value;
        if (key) body.api_key = key;   // leave blank to keep the saved key
        await api('/asr-config', { method: 'PUT', body });
        $('#asr-key').value = '';
        toast(t('saved'), 'ok');
        const acfg = await api('/asr-config');
        $('#asr-key-status').textContent = acfg.has_api_key
          ? t('ai_key_set') + ' ' + acfg.api_key_masked : '';
      } catch (e) { toast(e.message, 'error'); }
    };
    $('#tag-add').onclick = () => tagForm(null, refreshAll);
    $('#cf-add-patient').onclick = () => fieldForm('patient', null, refreshAll);
    $('#cf-add-session').onclick = () => fieldForm('session', null, refreshAll);
    $('#pw-save').onclick = async () => {
      try {
        await api('/change-password', { method: 'POST', body: {
          current_password: $('#pw-cur').value, new_password: $('#pw-new').value } });
        toast(t('saved'), 'ok');
      } catch (e) { toast(e.message, 'error'); }
    };

    // Tags
    $('#tag-list').innerHTML = S.tags.length ? S.tags.map(tg =>
      '<div class="info-row"><span class="k"><span class="tag" style="background:' + esc(tg.color) + '">' +
      esc(tg.name) + '</span></span><span class="v">' +
      '<button class="btn btn-sm btn-ghost" data-tagedit="' + tg.id + '">' + esc(t('edit')) + '</button> ' +
      '<button class="btn btn-sm btn-danger" data-tagdel="' + tg.id + '">' + esc(t('delete')) + '</button>' +
      '</span></div>').join('') : '<div class="muted">' + esc(t('no_data')) + '</div>';
    document.querySelectorAll('[data-tagedit]').forEach(b => b.onclick = () =>
      tagForm(S.tags.find(x => x.id === Number(b.dataset.tagedit)), refreshAll));
    document.querySelectorAll('[data-tagdel]').forEach(b => b.onclick = () =>
      confirmDialog(t('remove_tag_confirm'), async () => {
        await api('/tags/' + b.dataset.tagdel, { method: 'DELETE' });
        toast(t('deleted'), 'ok'); refreshAll();
      }));

    renderFieldList('patient', $('#cf-patient-list'), refreshAll);
    renderFieldList('session', $('#cf-session-list'), refreshAll);
  }

  async function setSettingAndReload(key, value) {
    await api('/settings', { method: 'PUT', body: { key, value } });
    if (key === 'language') setLang(value);
    await refreshAll();
  }

  function renderFieldList(entity, container, onDone) {
    const defs = S.fieldDefs[entity];
    container.innerHTML = defs.length ? defs.map((f, i) =>
      '<div class="info-row"><span class="k">' + esc(f.label) +
      ' <span class="muted">(' + esc(f.field_type) + (f.hidden ? ', ' + esc(t('hidden')) : '') + ')</span></span>' +
      '<span class="v">' +
      (i > 0 ? '<button class="btn btn-sm btn-ghost" data-up="' + f.id + '">' + esc(t('move_up')) + '</button> ' : '') +
      (i < defs.length - 1 ? '<button class="btn btn-sm btn-ghost" data-down="' + f.id + '">' + esc(t('move_down')) + '</button> ' : '') +
      '<button class="btn btn-sm btn-ghost" data-fedit="' + f.id + '">' + esc(t('edit')) + '</button> ' +
      '<button class="btn btn-sm btn-danger" data-fdel="' + f.id + '">' + esc(t('remove_field')) + '</button>' +
      '</span></div>').join('') : '<div class="muted">' + esc(t('no_data')) + '</div>';

    container.querySelectorAll('[data-fedit]').forEach(b => b.onclick = () =>
      fieldForm(entity, defs.find(x => x.id === Number(b.dataset.fedit)), onDone));
    container.querySelectorAll('[data-fdel]').forEach(b => b.onclick = () => {
      const ov = openModal(t('remove_field'), '<p style="font-size:.9rem">' + esc(t('remove_field_confirm')) + '</p>',
        '<button class="btn btn-ghost" id="fdel-cancel">' + esc(t('cancel')) + '</button>' +
        '<button class="btn btn-ghost" id="fdel-keep">' + esc(t('keep_values')) + '</button>' +
        '<button class="btn btn-danger" id="fdel-purge">' + esc(t('purge')) + '</button>');
      $('#fdel-cancel', ov).onclick = () => ov.remove();
      $('#fdel-keep', ov).onclick = async () => {
        await api('/custom-fields/' + b.dataset.fdel + '?mode=archive', { method: 'DELETE' });
        ov.remove(); toast(t('saved'), 'ok'); onDone();
      };
      $('#fdel-purge', ov).onclick = async () => {
        await api('/custom-fields/' + b.dataset.fdel + '?mode=purge', { method: 'DELETE' });
        ov.remove(); toast(t('deleted'), 'ok'); onDone();
      };
    });
    container.querySelectorAll('[data-up]').forEach(b => b.onclick = () => moveField(entity, defs, Number(b.dataset.up), -1, onDone));
    container.querySelectorAll('[data-down]').forEach(b => b.onclick = () => moveField(entity, defs, Number(b.dataset.down), 1, onDone));
  }

  async function moveField(entity, defs, id, dir, onDone) {
    const ids = defs.map(f => f.id);
    const i = ids.indexOf(id);
    const j = i + dir;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    await api('/custom-fields/' + entity + '/reorder', { method: 'POST', body: { ids } });
    onDone();
  }

  function fieldForm(entity, f, onDone) {
    const body =
      '<div class="form-grid">' +
        fieldHTML({ id: 'ff_label', label: t('field_label'), type: 'text', required: true, full: true,
          value: f ? f.label : '' }) +
        fieldHTML({ id: 'ff_type', label: t('field_type'), type: 'select',
          value: f ? f.field_type : 'short_text',
          options: FIELD_TYPE_KEYS.map(k => ({ value: k, label: k })) }) +
        fieldHTML({ id: 'ff_opts', label: t('field_options'), type: 'text', full: true,
          value: f && (f.field_type === 'dropdown' || f.field_type === 'multiselect')
            ? JSON.parse(f.options).join(', ') : '' }) +
        fieldHTML({ id: 'ff_hidden', label: t('hidden'), type: 'checkbox', value: f ? !!f.hidden : false, full: true }) +
      '</div>';
    const ov = openModal(f ? t('edit') : t('add_field'), body,
      '<button class="btn btn-ghost" id="ff-cancel">' + esc(t('cancel')) + '</button>' +
      '<button class="btn btn-primary" id="ff-save">' + esc(t('save')) + '</button>');
    $('#ff-cancel', ov).onclick = () => ov.remove();
    $('#ff-save', ov).onclick = async () => {
      const v = formValues(ov, ['ff_label', 'ff_type', 'ff_opts', 'ff_hidden']);
      if (!v.ff_label.trim()) { toast(t('required_fields'), 'error'); return; }
      const options = v.ff_opts ? v.ff_opts.split(',').map(s => s.trim()).filter(Boolean) : [];
      try {
        if (f) await api('/custom-fields/' + f.id, { method: 'PATCH', body: {
          label: v.ff_label, field_type: v.ff_type, options, hidden: !!v.ff_hidden } });
        else await api('/custom-fields', { method: 'POST', body: {
          entity, label: v.ff_label, field_type: v.ff_type, options } });
        ov.remove(); toast(t('saved'), 'ok'); onDone();
      } catch (e) { toast(e.message, 'error'); }
    };
  }

  function tagForm(tag, onDone) {
    const body =
      '<div class="form-grid">' +
        fieldHTML({ id: 'tf_name', label: t('tag_name'), type: 'text', required: true, full: true,
          value: tag ? tag.name : '' }) +
        fieldHTML({ id: 'tf_color', label: t('tag_color'), type: 'text', full: true,
          value: tag ? tag.color : '#5f7d6b', attrs: ' maxlength="7"' }) +
      '</div>';
    const ov = openModal(tag ? t('edit') + ' — ' + tag.name : t('add_tag'), body,
      '<button class="btn btn-ghost" id="tf-cancel">' + esc(t('cancel')) + '</button>' +
      '<button class="btn btn-primary" id="tf-save">' + esc(t('save')) + '</button>');
    $('#tf-cancel', ov).onclick = () => ov.remove();
    $('#tf-save', ov).onclick = async () => {
      const v = formValues(ov, ['tf_name', 'tf_color']);
      if (!v.tf_name.trim()) { toast(t('required_fields'), 'error'); return; }
      try {
        if (tag) await api('/tags/' + tag.id, { method: 'PATCH', body: { name: v.tf_name, color: v.tf_color } });
        else await api('/tags', { method: 'POST', body: { name: v.tf_name, color: v.tf_color } });
        ov.remove(); toast(t('saved'), 'ok'); onDone();
      } catch (e) { toast(e.message, 'error'); }
    };
  }

  // ---------------------------------------------------------------- boot
  window.addEventListener('hashchange', () => {
    const parts = location.hash.replace('#', '').split('/');
    if (parts[0] && S.me) navigate(parts[0], parts[1] || null);
  });

  (async function boot() {
    setLang(S.lang);
    try {
      S.me = await api('/me');
      S.settings = await api('/settings');
      if (S.settings.language) setLang(S.settings.language);
      const parts = location.hash.replace('#', '').split('/');
      S.route = { page: parts[0] || 'dashboard', param: parts[1] || null };
      await refreshAll();
    } catch (e) {
      renderLogin();
    }
  })();
})();
