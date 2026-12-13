"""Jalali (Persian) <-> Gregorian date conversion.

Port of the well-known jalaali algorithm (jalaali-js / jalaali-python).
Dates are always stored internally as Gregorian ISO strings (YYYY-MM-DD);
conversion happens only for display.
"""
from datetime import date, timedelta


def _div(a, b):
    return int(a // b) if (a >= 0) == (b >= 0) else -int(-a // b)


def _mod(a, b):
    # Truncating modulo, matching the reference implementation.
    return a - _div(a, b) * b


_BREAKS = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210,
           1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178]


def jal_cal(jy, without_leap=False):
    bl = len(_BREAKS)
    gy = jy + 621
    leap_j = -14
    jp = _BREAKS[0]

    if jy < jp or jy >= _BREAKS[bl - 1]:
        raise ValueError('Invalid Jalaali year %s' % jy)

    jump = leap = 0
    for i in range(1, bl):
        jm = _BREAKS[i]
        jump = jm - jp
        if jy < jm:
            break
        leap_j = leap_j + _div(jump, 33) * 8 + _div(_mod(jump, 33), 4)
        jp = jm

    n = jy - jp
    leap_j = leap_j + _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4)
    if _mod(jump, 33) == 4 and jump - n == 4:
        leap_j += 1

    leap_g = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g

    if not without_leap:
        if jump - n < 6:
            n = n - jump + _div(jump + 4, 33) * 33
        leap = _mod(_mod(n + 1, 33) - 1, 4)
        if leap == -1:
            leap = 4

    return {'leap': leap, 'gy': gy, 'march': march}


def g2d(gy, gm, gd):
    d = _div((gy + _div(gm - 8, 6) + 100100) * 1461, 4) \
        + _div(153 * _mod(gm + 9, 12) + 2, 5) + gd - 34840408
    d = d - _div(_div(gy + 100100 + _div(gm - 8, 6), 100) * 3, 4) + 752
    return d


def d2g(jdn):
    j = 4 * jdn + 139361631
    j = j + _div(_div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
    i = _div(_mod(j, 1461), 4) * 5 + 308
    gd = _div(_mod(i, 153), 5) + 1
    gm = _mod(_div(i, 153), 12) + 1
    gy = _div(j, 1461) - 100100 + _div(8 - gm, 6)
    return {'gy': gy, 'gm': gm, 'gd': gd}


def j2d(jy, jm, jd):
    r = jal_cal(jy, True)
    return g2d(r['gy'], 3, r['march']) + (jm - 1) * 31 - _div(jm, 7) * (jm - 7) + jd - 1


def d2j(jdn):
    gy = d2g(jdn)['gy']
    jy = gy - 621
    r = jal_cal(jy, False)
    jdn1f = g2d(gy, 3, r['march'])
    jd, jm, k = 0, 0, jdn - jdn1f
    if k >= 0:
        if k <= 185:
            jm = 1 + _div(k, 31)
            jd = _mod(k, 31) + 1
            return {'jy': jy, 'jm': jm, 'jd': jd}
        k -= 186
    else:
        jy -= 1
        k += 179
        if r['leap'] == 1:
            k += 1
    jm = 7 + _div(k, 30)
    jd = _mod(k, 30) + 1
    return {'jy': jy, 'jm': jm, 'jd': jd}


def is_leap_jalaali_year(jy):
    return jal_cal(jy, False)['leap'] == 0


def jalaali_month_length(jy, jm):
    if jm <= 6:
        return 31
    if jm <= 11:
        return 30
    return 30 if is_leap_jalaali_year(jy) else 29


def to_jalaali(gy, gm, gd):
    return d2j(g2d(gy, gm, gd))


def to_gregorian(jy, jm, jd):
    g = d2g(j2d(jy, jm, jd))
    return date(g['gy'], g['gm'], g['gd'])


_PERSIAN_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')

JALALI_MONTHS_FA = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور',
                    'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند']


def format_jalaali(iso_date, persian_digits=False, with_month_name=False):
    """Format an ISO date string as a Jalali date."""
    y, m, d = (int(x) for x in iso_date.split('-'))
    j = to_jalaali(y, m, d)
    if with_month_name:
        s = '%d %s %d' % (j['jd'], JALALI_MONTHS_FA[j['jm'] - 1], j['jy'])
    else:
        s = '%04d/%02d/%02d' % (j['jy'], j['jm'], j['jd'])
    return s.translate(_PERSIAN_DIGITS) if persian_digits else s
