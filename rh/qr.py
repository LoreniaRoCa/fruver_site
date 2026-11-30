"""
Código QR en SVG sin librerías externas (ISO/IEC 18004: modo byte, corrección M, versiones 1 a 10).

Se genera en el portal, y no con un servicio de internet, porque el contenido es un enlace que inicia sesión.
"""

# versión: (bytes de corrección por bloque, [(bloques, bytes de datos por bloque), ...]) para corrección M
BLOQUES_M = {
    1: (10, [(1, 16)]), 2: (16, [(1, 28)]), 3: (26, [(1, 44)]), 4: (18, [(2, 32)]), 5: (24, [(2, 43)]),
    6: (16, [(4, 27)]), 7: (18, [(4, 31)]), 8: (22, [(2, 38), (2, 39)]), 9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}
ALINEACION = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
              9: [6, 26, 46], 10: [6, 28, 50]}

# Aritmética de GF(256) con el polinomio 0x11D
EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i], LOG[_x] = _x, _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else EXP[LOG[a] + LOG[b]]


def _correccion(datos, n):
    generador = [1]
    for i in range(n):
        nuevo = [0] * (len(generador) + 1)
        for j, c in enumerate(generador):
            nuevo[j] ^= c
            nuevo[j + 1] ^= _mul(c, EXP[i])
        generador = nuevo
    resto = list(datos) + [0] * n
    for i in range(len(datos)):
        factor = resto[i]
        if factor:
            for j, c in enumerate(generador):
                resto[i + j] ^= _mul(c, factor)
    return resto[-n:]


def _codewords(datos):
    """Versión mínima donde cabe y sus bytes ya intercalados (datos y corrección)."""
    for version, (n_ec, grupos) in BLOQUES_M.items():
        capacidad = sum(b * d for b, d in grupos)
        bits_largo = 8 if version < 10 else 16
        if 4 + bits_largo + 8 * len(datos) <= capacidad * 8:
            break
    else:
        raise ValueError('El texto es demasiado largo para el código QR')
    bits = '0100' + format(len(datos), f'0{bits_largo}b') + ''.join(format(b, '08b') for b in datos)
    bits += '0' * min(4, capacidad * 8 - len(bits))
    bits += '0' * (-len(bits) % 8)
    palabras = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    relleno = (0xEC, 0x11)
    n = 0
    while len(palabras) < capacidad:
        palabras.append(relleno[n % 2])
        n += 1
    bloques, pos = [], 0
    for cantidad, largo in grupos:
        for _ in range(cantidad):
            bloques.append(palabras[pos:pos + largo])
            pos += largo
    ecs = [_correccion(b, n_ec) for b in bloques]
    salida = [b[i] for i in range(max(map(len, bloques))) for b in bloques if i < len(b)]
    salida += [e[i] for i in range(n_ec) for e in ecs]
    return version, salida


MASCARAS = [
    lambda f, c: (f + c) % 2 == 0, lambda f, c: f % 2 == 0, lambda f, c: c % 3 == 0, lambda f, c: (f + c) % 3 == 0,
    lambda f, c: (f // 2 + c // 3) % 2 == 0, lambda f, c: (f * c) % 2 + (f * c) % 3 == 0,
    lambda f, c: ((f * c) % 2 + (f * c) % 3) % 2 == 0, lambda f, c: ((f + c) % 2 + (f * c) % 3) % 2 == 0,
]


def _bch(valor, polinomio, n):
    resto = valor << n
    while resto.bit_length() > n:
        resto ^= polinomio << (resto.bit_length() - n - 1)
    return (valor << n) | resto


def _dibujar(version, codewords, mascara):
    lado = 17 + 4 * version
    m = [[None] * lado for _ in range(lado)]

    def poner(f, c, v):
        if 0 <= f < lado and 0 <= c < lado:
            m[f][c] = bool(v)

    for f0, c0 in ((0, 0), (0, lado - 7), (lado - 7, 0)):            # patrones de las esquinas con su separador
        for f in range(-1, 8):
            for c in range(-1, 8):
                d = max(abs(f - 3), abs(c - 3))
                poner(f0 + f, c0 + c, d in (0, 1, 3))
    for f in ALINEACION[version]:                                    # patrones de alineación
        for c in ALINEACION[version]:
            if m[f][c] is None:
                for df in range(-2, 3):
                    for dc in range(-2, 3):
                        poner(f + df, c + dc, max(abs(df), abs(dc)) != 1)
    for i in range(8, lado - 8):                                     # sincronía
        m[6][i] = m[i][6] = i % 2 == 0

    formato = _bch(mascara, 0x537, 10) ^ 0x5412                      # corrección M = 00
    for i in range(15):
        v = formato >> i & 1
        poner(i if i < 6 else i + 1 if i < 8 else lado - 15 + i, 8, v)
        poner(8, lado - 1 - i if i < 8 else 7 if i == 8 else 14 - i, v)
    m[lado - 8][8] = True
    if version >= 7:
        info = _bch(version, 0x1F25, 12)
        for i in range(18):
            m[i // 3][lado - 11 + i % 3] = m[lado - 11 + i % 3][i // 3] = bool(info >> i & 1)

    bits = ''.join(format(b, '08b') for b in codewords)              # datos en zigzag, de derecha a izquierda
    n, sube, col = 0, True, lado - 1
    while col > 0:
        if col == 6:
            col -= 1
        for f in (range(lado - 1, -1, -1) if sube else range(lado)):
            for c in (col, col - 1):
                if m[f][c] is None:
                    bit = n < len(bits) and bits[n] == '1'
                    m[f][c] = bit != MASCARAS[mascara](f, c)
                    n += 1
        sube, col = not sube, col - 2
    return m


def _penalizacion(m):
    lado, total = len(m), 0
    for lineas in (m, list(zip(*m))):
        for linea in lineas:
            texto = ''.join('1' if x else '0' for x in linea)
            corrida = 1
            for i in range(1, lado + 1):
                if i < lado and texto[i] == texto[i - 1]:
                    corrida += 1
                else:
                    total += corrida - 2 if corrida >= 5 else 0
                    corrida = 1
            for i in range(lado - 10):
                total += 40 if texto[i:i + 11] in ('10111010000', '00001011101') else 0
    for f in range(lado - 1):
        for c in range(lado - 1):
            total += 3 if m[f][c] == m[f][c + 1] == m[f + 1][c] == m[f + 1][c + 1] else 0
    oscuros = sum(map(sum, m))
    return total + 10 * int(abs(oscuros * 100 / lado ** 2 - 50) // 5)


def matriz_qr(texto, mascara=None):
    version, codewords = _codewords(texto.encode('utf-8'))
    if mascara is not None:
        return _dibujar(version, codewords, mascara)
    return min((_dibujar(version, codewords, i) for i in range(8)), key=_penalizacion)


def qr_svg(texto):
    """SVG con margen de 4 módulos; se escala con CSS."""
    m = matriz_qr(texto)
    lado = len(m) + 8
    trazos = ''.join(f'M{c + 4} {f + 4}h1v1h-1z' for f, fila in enumerate(m) for c, v in enumerate(fila) if v)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {lado} {lado}" shape-rendering="crispEdges" role="img">'
            f'<rect width="{lado}" height="{lado}" fill="#fff"/><path d="{trazos}" fill="#000"/></svg>')
