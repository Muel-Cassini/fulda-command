"""WGS84 / UTM 32N, northern hemisphere. Snyder series, local theatre only.

No datum conversion is performed here. Source ETRS89 data is transformed by
PROJ at build time. These routines address game WGS84 coordinates only.
"""
import math

A = 6378137.0
E2 = 0.0066943799901413165
EP2 = E2 / (1 - E2)
K = 0.9996


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def to_utm32(lon, lat):
    if not all(_number(v) for v in (lon, lat)) or not (6 <= lon <= 12 and 0 <= lat <= 84):
        raise ValueError('Expected finite WGS84 lon/lat in northern UTM zone 32')
    p, l = math.radians(lat), math.radians(lon - 9)
    s, c, t = math.sin(p), math.cos(p), math.tan(p)
    n = A / math.sqrt(1 - E2 * s * s)
    T, C, v = t*t, EP2*c*c, c*l
    m = A*((1-E2/4-3*E2**2/64-5*E2**3/256)*p
           -(3*E2/8+3*E2**2/32+45*E2**3/1024)*math.sin(2*p)
           +(15*E2**2/256+45*E2**3/1024)*math.sin(4*p)
           -(35*E2**3/3072)*math.sin(6*p))
    x = 500000+K*n*(v+(1-T+C)*v**3/6+(5-18*T+T*T+72*C-58*EP2)*v**5/120)
    y = K*(m+n*t*(v*v/2+(5-T+9*C+4*C*C)*v**4/24
                  +(61-58*T+T*T+600*C-330*EP2)*v**6/720))
    return x, y


def to_wgs84(x, y):
    if not all(_number(v) for v in (x, y)) or not (100000 <= x <= 900000 and 0 <= y <= 9400000):
        raise ValueError('Expected finite northern UTM 32N easting/northing in metres')
    m = y/K
    mu = m/(A*(1-E2/4-3*E2**2/64-5*E2**3/256))
    e1 = (1-math.sqrt(1-E2))/(1+math.sqrt(1-E2))
    p = (mu+(3*e1/2-27*e1**3/32)*math.sin(2*mu)
         +(21*e1**2/16-55*e1**4/32)*math.sin(4*mu)
         +(151*e1**3/96)*math.sin(6*mu)+(1097*e1**4/512)*math.sin(8*mu))
    s, c, t = math.sin(p), math.cos(p), math.tan(p)
    n = A/math.sqrt(1-E2*s*s)
    r = A*(1-E2)/(1-E2*s*s)**1.5
    T, C, d = t*t, EP2*c*c, (x-500000)/(n*K)
    lat = p-(n*t/r)*(d*d/2-(5+3*T+10*C-4*C*C-9*EP2)*d**4/24
                        +(61+90*T+298*C+45*T*T-252*EP2-3*C*C)*d**6/720)
    lon = math.radians(9)+(d-(1+2*T+C)*d**3/6
                            +(5-2*C+28*T-3*C*C+8*EP2+24*T*T)*d**5/120)/c
    return math.degrees(lon), math.degrees(lat)
